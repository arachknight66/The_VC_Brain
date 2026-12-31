"""/api/v1 companies routes."""
from __future__ import annotations

import hashlib
import json
import base64
import math
import os
import re
import secrets
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from urllib.parse import quote

from fastapi import (
    APIRouter,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from pydantic import ValidationError

from api import semantic_search
from api.artifacts import (
    MAX_ARTIFACT_BYTES,
    ArtifactExtractionBusy,
    ArtifactInputError,
    extract_uploaded_document,
)
from api.database import DatabaseUnavailable
from api.deps import (
    _decode_cursor,
    _excerpt_contains_numeric_value,
    _identity,
    _load_task,
    _lock_organization,
    _prevent_last_admin_loss,
    _require_admin,
    _require_writer,
    _role,
    _validate_task_assignee,
    jobs,
    list_user_organizations,
    organization_operations_overview,
    run_in_threadpool,
    tenant_connection,
)
from api.jobs import (
    ArtifactStorageIdempotencyConflict,
    ArtifactStorageQuotaExceeded,
    ArtifactStorageUnavailable,
    DuplicateCompanyError,
    IdempotencyConflictError,
    JobNotFoundError,
    RateLimitExceeded,
    SignalAlreadyPromotedError,
    SignalNotPromotableError,
)
from api.notifications import (
    NotificationConfigurationError,
    encrypt_webhook,
    validate_slack_webhook,
)
from api.private_storage import PrivateStorageError, SupabasePrivateStorage
from api.schemas.v1 import (
    CompanyNoteCreate,
    CompanyRatingWrite,
    CompanyStagePatch,
    CompanyTaskCreate,
    CompanyTaskPatch,
    DecisionScenarioWrite,
    IcDecisionCreate,
    IntakeAccepted,
    IntakeRequest,
    InvitationAccept,
    InvitationCreate,
    MembershipRoleUpdate,
    MetricObservationCreate,
    MetricObservationReview,
    OrganizationBudgetUpdate,
    OrganizationDeletionConfirmation,
    SavedSearchCreate,
    SemanticIndexAccepted,
    SemanticIndexRequest,
    SignalPromotionAccepted,
    SignalPromotionRequest,
    SignalReviewAction,
    SlackWebhookUpdate,
    SourcingPreviewResult,
    SourcingReviewBatch,
    SourcingScanAccepted,
    SourcingScanRequest,
    TrackedMetricCreate,
    WatchlistCreate,
)
from memory.signals import Signal

router = APIRouter()


@router.get("/companies/search")
def search_companies(
    request: Request,
    q: str = Query("", max_length=240),
    sector: str | None = Query(None, max_length=120),
    stage: str | None = Query(None, max_length=80),
    limit: int = Query(25, ge=1, le=100),
    cursor: str | None = Query(None, max_length=1024),
) -> dict:
    identity = _identity(request)
    after_time, after_id = _decode_cursor(cursor)
    clauses = ["organization_id = %s"]
    params: list[object] = [identity.organization_id]
    if q.strip():
        clauses.append("to_tsvector('simple', name) @@ plainto_tsquery('simple', %s)")
        params.append(q.strip())
    if sector:
        clauses.append("sector = %s")
        params.append(sector)
    if stage:
        clauses.append("stage = %s")
        params.append(stage)
    if after_time and after_id:
        clauses.append("(updated_at, id) < (%s, %s)")
        params.extend([after_time, after_id])
    params.append(limit + 1)
    sql_query = f"""SELECT id, name, website_url, sector, stage, geography, updated_at, pipeline_stage
                   FROM vc_companies WHERE {' AND '.join(clauses)}
                   ORDER BY updated_at DESC, id DESC LIMIT %s"""
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor_obj:
                cursor_obj.execute(sql_query, params)
                rows = cursor_obj.fetchall()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    has_more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = None
    if has_more and rows:
        stamp = rows[-1][6].isoformat()
        next_cursor = base64.urlsafe_b64encode(
            json.dumps({"updated_at": stamp, "id": rows[-1][0]}, separators=(",", ":")).encode()
        ).rstrip(b"=").decode()
    return {
        "results": [
            {"company_id": row[0], "name": row[1], "website_url": row[2], "sector": row[3],
             "stage": row[4], "geography": row[5], "updated_at": row[6], "pipeline_stage": row[7]}
            for row in rows
        ],
        "next_cursor": next_cursor,
    }

@router.get("/companies/semantic-search")
def semantic_search_companies(
    request: Request,
    q: str = Query(..., min_length=1, max_length=500),
    limit: int = Query(20, ge=1, le=50),
    use_embeddings: bool = Query(False),
    external_processing_acknowledged: bool = Query(False),
) -> dict:
    identity = _identity(request)
    query = q.strip()
    if not query:
        raise HTTPException(status_code=422, detail="Search query must not be blank")
    if use_embeddings and not external_processing_acknowledged:
        raise HTTPException(status_code=422, detail="Acknowledge external embedding-provider processing before enabling semantic search")
    try:
        result = semantic_search.search(
            identity.organization_id, identity.user_id, query, limit=limit,
            use_embeddings=use_embeddings,
        )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:  # provider/network errors do not silently broaden access
        raise HTTPException(status_code=503, detail="Semantic search is temporarily unavailable") from exc
    return result

@router.post("/companies/{company_id}/semantic-index", response_model=SemanticIndexAccepted, status_code=202)
def enqueue_semantic_index(
    company_id: str,
    payload: SemanticIndexRequest,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    """Request explicitly acknowledged, tenant-scoped indexing of one summary."""
    _require_writer(request)
    identity = _identity(request)
    if not idempotency_key or not re.fullmatch(r"[A-Za-z0-9._:-]{8,200}", idempotency_key):
        raise HTTPException(status_code=400, detail="A valid Idempotency-Key header is required")
    try:
        result = jobs.enqueue_semantic_index(
            organization_id=identity.organization_id,
            user_id=identity.user_id,
            company_id=company_id,
            entity_type=payload.entity_type,
            entity_id=payload.evaluation_id if payload.entity_type == "evaluation" else company_id,
            idempotency_key=idempotency_key,
        )
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail={"code": "idempotency_conflict", "message": str(exc)}) from exc
    except JobNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RateLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=str(exc), headers={"Retry-After": str(exc.retry_after_seconds)}) from exc
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    response.headers["Idempotency-Replayed"] = "true" if result["replayed"] else "false"
    return {"job_id": result["job_id"], "replayed": result["replayed"], "status": "queued"}

@router.get("/companies/{company_id}")
def get_company(company_id: str, request: Request) -> dict:
    """Return a tenant-scoped company dossier and immutable evaluation history."""
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT id, name, website_url, sector, stage, geography, profile,
                              created_at, updated_at, version, pipeline_stage
                       FROM vc_companies WHERE organization_id = %s AND id = %s""",
                    (identity.organization_id, company_id),
                )
                company = cursor.fetchone()
                if not company:
                    raise HTTPException(status_code=404, detail="Company not found")

                cursor.execute(
                    """SELECT id, body, created_by, created_at
                       FROM vc_company_notes
                       WHERE organization_id = %s AND company_id = %s
                       ORDER BY created_at DESC, id DESC LIMIT 100""",
                    (identity.organization_id, company_id),
                )
                notes = cursor.fetchall()
                cursor.execute(
                    """SELECT id, evaluation_id, outcome, rationale, decided_by, decided_at
                       FROM vc_ic_decisions
                       WHERE organization_id = %s AND company_id = %s
                       ORDER BY decided_at DESC, id DESC LIMIT 100""",
                    (identity.organization_id, company_id),
                )
                decisions = cursor.fetchall()
                cursor.execute(
                    """SELECT task.id, task.title, task.description, task.status,
                              CASE WHEN active_member.user_id IS NULL THEN NULL ELSE task.assigned_to END,
                              assignee.display_name, assignee.email, task.due_at, task.version,
                              task.created_by, task.updated_by, task.created_at, task.updated_at,
                              task.completed_at
                       FROM vc_company_tasks AS task
                       LEFT JOIN vc_memberships AS active_member
                         ON active_member.organization_id = task.organization_id
                        AND active_member.user_id = task.assigned_to AND active_member.revoked_at IS NULL
                       LEFT JOIN vc_users AS assignee ON assignee.id = active_member.user_id
                       WHERE task.organization_id = %s AND task.company_id = %s
                       ORDER BY task.status, task.due_at NULLS LAST, task.updated_at DESC LIMIT 200""",
                    (identity.organization_id, company_id),
                )
                tasks = cursor.fetchall()
                cursor.execute(
                    """SELECT rating.id, rating.rater_user_id, user_row.display_name,
                              user_row.email, rating.score, rating.rationale, rating.version,
                              rating.updated_at
                       FROM vc_company_ratings AS rating
                       JOIN vc_memberships AS active_member
                         ON active_member.organization_id = rating.organization_id
                        AND active_member.user_id = rating.rater_user_id AND active_member.revoked_at IS NULL
                       JOIN vc_users AS user_row ON user_row.id = rating.rater_user_id
                       WHERE rating.organization_id = %s AND rating.company_id = %s
                       ORDER BY rating.updated_at DESC, rating.id LIMIT 100""",
                    (identity.organization_id, company_id),
                )
                ratings = cursor.fetchall()

                cursor.execute(
                    """SELECT id, run_number, status, result_json, model_version,
                              prompt_version, score_formula_version, created_at, completed_at
                       FROM vc_evaluations
                       WHERE organization_id = %s AND company_id = %s
                       ORDER BY run_number DESC LIMIT 50""",
                    (identity.organization_id, company_id),
                )
                evaluations = cursor.fetchall()
                evaluation_ids = [row[0] for row in evaluations]
                evidence_by_evaluation: dict[str, list[dict]] = {evaluation_id: [] for evaluation_id in evaluation_ids}
                claims_by_evaluation: dict[str, list[dict]] = {evaluation_id: [] for evaluation_id in evaluation_ids}
                artifacts_by_evaluation: dict[str, list[dict]] = {evaluation_id: [] for evaluation_id in evaluation_ids}
                if evaluation_ids:
                    placeholders = ",".join(["%s"] * len(evaluation_ids))
                    cursor.execute(
                        f"""SELECT artifact.id, artifact.evaluation_id, artifact.artifact_type,
                                   artifact.original_filename, artifact.content_type, artifact.byte_size,
                                   artifact.sha256, count(page.page_number)
                            FROM vc_artifacts AS artifact
                            LEFT JOIN vc_artifact_pages AS page
                              ON page.organization_id=artifact.organization_id
                             AND page.artifact_id=artifact.id
                            WHERE artifact.organization_id=%s
                              AND artifact.evaluation_id IN ({placeholders})
                            GROUP BY artifact.id
                            ORDER BY artifact.created_at DESC""",
                        (identity.organization_id, *evaluation_ids),
                    )
                    for row in cursor.fetchall():
                        artifacts_by_evaluation[row[1]].append({
                            "artifact_id": row[0], "artifact_type": row[2],
                            "filename": row[3], "content_type": row[4], "byte_size": row[5],
                            "sha256": row[6], "page_count": row[7],
                        })
                    cursor.execute(
                        f"""SELECT id, evaluation_id, source_category, source_name, source_url,
                                   excerpt, observed_at, provenance, confidence
                            FROM vc_evidence WHERE organization_id = %s
                              AND evaluation_id IN ({placeholders})
                            ORDER BY observed_at DESC""",
                        (identity.organization_id, *evaluation_ids),
                    )
                    for row in cursor.fetchall():
                        evidence_by_evaluation[row[1]].append({
                            "evidence_id": row[0], "source_category": row[2], "source_name": row[3],
                            "source_url": row[4], "excerpt": row[5], "observed_at": row[6],
                            "provenance": row[7], "evidence_confidence": row[8],
                        })

                    cursor.execute(
                        f"""SELECT claim.id, claim.evaluation_id, claim.claim_text, claim.source_kind,
                                   claim.status, claim.confidence, claim.created_at,
                                   claim.source_artifact_id, claim.source_page_number,
                                   link.evidence_id, link.supporting_excerpt
                            FROM vc_claims AS claim
                            LEFT JOIN vc_claim_evidence AS link
                              ON link.organization_id = claim.organization_id
                             AND link.claim_id = claim.id
                            WHERE claim.organization_id = %s
                              AND claim.evaluation_id IN ({placeholders})
                            ORDER BY claim.created_at, claim.id""",
                        (identity.organization_id, *evaluation_ids),
                    )
                    claim_rows = cursor.fetchall()
                    claims_by_id: dict[str, dict] = {}
                    for row in claim_rows:
                        claim = claims_by_id.get(row[0])
                        if claim is None:
                            claim = {
                                "claim_id": row[0], "claim_text": row[2], "source_kind": row[3],
                                "status": row[4], "model_confidence": row[5], "created_at": row[6],
                                "source_artifact_id": row[7], "source_page_number": row[8],
                                "evidence_references": [],
                            }
                            claims_by_id[row[0]] = claim
                            claims_by_evaluation[row[1]].append(claim)
                        if row[9] is not None:
                            claim["evidence_references"].append({
                                "evidence_id": row[9], "supporting_excerpt": row[10],
                            })
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    company_result = {
        "company_id": company[0], "name": company[1], "website_url": company[2],
        "sector": company[3], "stage": company[4], "geography": company[5],
        "profile": company[6], "created_at": company[7], "updated_at": company[8],
        "version": company[9], "pipeline_stage": company[10],
    }
    evaluation_results = []
    for row in evaluations:
        result = row[3]
        if isinstance(result, str):
            try:
                result = json.loads(result)
            except json.JSONDecodeError:
                result = None
        evaluation_results.append({
            "evaluation_id": row[0], "run_number": row[1], "status": row[2],
            "result": result, "model_version": row[4], "prompt_version": row[5],
            "score_formula_version": row[6], "created_at": row[7], "completed_at": row[8],
            "evidence": evidence_by_evaluation[row[0]],
            "claims": claims_by_evaluation[row[0]],
            "artifacts": artifacts_by_evaluation[row[0]],
        })
    return {
        "company": company_result,
        "evaluations": evaluation_results,
        "notes": [
            {"note_id": row[0], "body": row[1], "author_id": row[2], "created_at": row[3]}
            for row in notes
        ],
        "decisions": [
            {"decision_id": row[0], "evaluation_id": row[1], "outcome": row[2],
             "rationale": row[3], "decided_by": row[4], "decided_at": row[5]}
            for row in decisions
        ],
        "tasks": [
            {"task_id": row[0], "title": row[1], "description": row[2], "status": row[3],
             "assigned_to": row[4], "assignee_name": row[5], "assignee_email": row[6],
             "due_at": row[7], "version": row[8], "created_by": row[9], "updated_by": row[10],
             "created_at": row[11], "updated_at": row[12], "completed_at": row[13]}
            for row in tasks
        ],
        "ratings": [
            {"rating_id": row[0], "rater_user_id": row[1], "rater_name": row[2],
             "rater_email": row[3], "score": row[4], "rationale": row[5],
             "version": row[6], "updated_at": row[7]}
            for row in ratings
        ],
    }

@router.patch("/companies/{company_id}/pipeline-stage")
def update_company_stage(company_id: str, payload: CompanyStagePatch, request: Request) -> dict:
    """Update pipeline stage without changing funding round, with optimistic concurrency."""
    _require_writer(request)
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """UPDATE vc_companies SET pipeline_stage = %s, version = version + 1, updated_at = now()
                       WHERE organization_id = %s AND id = %s AND version = %s
                       RETURNING version""",
                    (payload.pipeline_stage, identity.organization_id, company_id, payload.expected_version),
                )
                row = cursor.fetchone()
                if not row:
                    cursor.execute(
                        "SELECT version FROM vc_companies WHERE organization_id = %s AND id = %s",
                        (identity.organization_id, company_id),
                    )
                    current = cursor.fetchone()
                    if not current:
                        raise HTTPException(status_code=404, detail="Company not found")
                    raise HTTPException(
                        status_code=409,
                        detail={"message": "Company pipeline stage changed in another session",
                                "current_version": current[0]},
                    )
                cursor.execute(
                    """INSERT INTO vc_audit_events
                         (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'changed company pipeline stage', %s::jsonb)""",
                    (uuid.uuid4().hex, identity.organization_id, identity.user_id,
                     json.dumps({"company_id": company_id, "pipeline_stage": payload.pipeline_stage,
                                 "version": row[0]})),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"company": {"company_id": company_id, "pipeline_stage": payload.pipeline_stage, "version": row[0]}}

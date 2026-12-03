"""/api/v1 decision scenarios and evaluation export routes."""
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


@router.get("/decision-scenarios")
def list_decision_scenarios(request: Request) -> dict:
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT id, name, assumptions, company_ids, version, created_by,
                              updated_by, created_at, updated_at
                       FROM vc_decision_scenarios WHERE organization_id = %s
                       ORDER BY updated_at DESC, id DESC""",
                    (identity.organization_id,),
                )
                rows = cursor.fetchall()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"scenarios": [
        {"scenario_id": row[0], "name": row[1], "assumptions": row[2],
         "company_ids": row[3], "version": row[4], "created_by": row[5],
         "updated_by": row[6], "created_at": row[7], "updated_at": row[8]}
        for row in rows
    ]}

@router.post("/decision-scenarios", status_code=201)
def create_decision_scenario(payload: DecisionScenarioWrite, request: Request) -> dict:
    _require_writer(request)
    identity = _identity(request)
    scenario_id = uuid.uuid4().hex
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                if payload.company_ids:
                    cursor.execute(
                        "SELECT count(*) FROM vc_companies WHERE organization_id = %s AND id = ANY(%s)",
                        (identity.organization_id, payload.company_ids),
                    )
                    if cursor.fetchone()[0] != len(payload.company_ids):
                        raise HTTPException(status_code=422, detail="Every scenario company must belong to this organization")
                cursor.execute(
                    """INSERT INTO vc_decision_scenarios
                         (id, organization_id, name, assumptions, company_ids, created_by, updated_by)
                       VALUES (%s, %s, %s, %s::jsonb, %s::jsonb, %s, %s)
                       RETURNING id, name, assumptions, company_ids, version, created_by,
                                 updated_by, created_at, updated_at""",
                    (scenario_id, identity.organization_id, payload.name,
                     json.dumps(payload.assumptions), json.dumps(payload.company_ids),
                     identity.user_id, identity.user_id),
                )
                row = cursor.fetchone()
                cursor.execute(
                    """INSERT INTO vc_audit_events
                         (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'created decision scenario', %s::jsonb)""",
                    (uuid.uuid4().hex, identity.organization_id, identity.user_id,
                     json.dumps({"scenario_id": scenario_id})),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"scenario_id": row[0], "name": row[1], "assumptions": row[2],
            "company_ids": row[3], "version": row[4], "created_by": row[5],
            "updated_by": row[6], "created_at": row[7], "updated_at": row[8]}

@router.put("/decision-scenarios/{scenario_id}")
def update_decision_scenario(scenario_id: str, payload: DecisionScenarioWrite, request: Request) -> dict:
    _require_writer(request)
    if payload.expected_version is None:
        raise HTTPException(status_code=422, detail="expected_version is required when updating a scenario")
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                if payload.company_ids:
                    cursor.execute(
                        "SELECT count(*) FROM vc_companies WHERE organization_id = %s AND id = ANY(%s)",
                        (identity.organization_id, payload.company_ids),
                    )
                    if cursor.fetchone()[0] != len(payload.company_ids):
                        raise HTTPException(status_code=422, detail="Every scenario company must belong to this organization")
                cursor.execute(
                    """UPDATE vc_decision_scenarios
                       SET name = %s, assumptions = %s::jsonb, company_ids = %s::jsonb,
                           updated_by = %s, updated_at = now(), version = version + 1
                       WHERE organization_id = %s AND id = %s AND version = %s
                       RETURNING id, name, assumptions, company_ids, version, created_by,
                                 updated_by, created_at, updated_at""",
                    (payload.name, json.dumps(payload.assumptions), json.dumps(payload.company_ids),
                     identity.user_id, identity.organization_id, scenario_id, payload.expected_version),
                )
                row = cursor.fetchone()
                if row is None:
                    cursor.execute(
                        "SELECT version FROM vc_decision_scenarios WHERE organization_id = %s AND id = %s",
                        (identity.organization_id, scenario_id),
                    )
                    current = cursor.fetchone()
                    if current is None:
                        raise HTTPException(status_code=404, detail="Decision scenario not found")
                    raise HTTPException(status_code=409, detail={"message": "Decision scenario changed", "current_version": current[0]})
                cursor.execute(
                    """INSERT INTO vc_audit_events
                         (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'updated decision scenario', %s::jsonb)""",
                    (uuid.uuid4().hex, identity.organization_id, identity.user_id,
                     json.dumps({"scenario_id": scenario_id, "version": row[4]})),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"scenario_id": row[0], "name": row[1], "assumptions": row[2],
            "company_ids": row[3], "version": row[4], "created_by": row[5],
            "updated_by": row[6], "created_at": row[7], "updated_at": row[8]}

@router.delete("/decision-scenarios/{scenario_id}", status_code=204)
def delete_decision_scenario(scenario_id: str, request: Request, expected_version: int = Query(..., ge=1)) -> Response:
    _require_writer(request)
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """DELETE FROM vc_decision_scenarios WHERE organization_id = %s AND id = %s AND version = %s
                       RETURNING id""",
                    (identity.organization_id, scenario_id, expected_version),
                )
                row = cursor.fetchone()
                if row is None:
                    cursor.execute(
                        "SELECT version FROM vc_decision_scenarios WHERE organization_id = %s AND id = %s",
                        (identity.organization_id, scenario_id),
                    )
                    current = cursor.fetchone()
                    if current is None:
                        raise HTTPException(status_code=404, detail="Decision scenario not found")
                    raise HTTPException(status_code=409, detail={"message": "Decision scenario changed", "current_version": current[0]})
                cursor.execute(
                    """INSERT INTO vc_audit_events
                         (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'deleted decision scenario', %s::jsonb)""",
                    (uuid.uuid4().hex, identity.organization_id, identity.user_id,
                     json.dumps({"scenario_id": scenario_id})),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(status_code=204)

@router.get("/companies/{company_id}/evaluations/{evaluation_id}/export")
def export_ic_package(
    company_id: str,
    evaluation_id: str,
    request: Request,
    format: Literal["markdown", "pdf"] = Query("markdown"),
) -> Response:
    """Build a private, authorized IC package from one immutable evaluation run."""
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT company.name, evaluation.id, evaluation.run_number, evaluation.status,
                              evaluation.result_json, evaluation.model_version, evaluation.prompt_version,
                              evaluation.score_formula_version, evaluation.created_at, evaluation.completed_at
                       FROM vc_companies AS company
                       JOIN vc_evaluations AS evaluation
                         ON evaluation.organization_id = company.organization_id
                        AND evaluation.company_id = company.id
                       WHERE company.organization_id = %s AND company.id = %s AND evaluation.id = %s""",
                    (identity.organization_id, company_id, evaluation_id),
                )
                evaluation_row = cursor.fetchone()
                if not evaluation_row:
                    raise HTTPException(status_code=404, detail="Evaluation not found for this company")
                cursor.execute(
                    """SELECT claim.id, claim.claim_text, claim.source_kind, claim.status,
                              claim.confidence, link.evidence_id, link.supporting_excerpt,
                              evidence.source_name, evidence.source_url, evidence.observed_at
                       FROM vc_claims AS claim
                       LEFT JOIN vc_claim_evidence AS link
                         ON link.organization_id = claim.organization_id AND link.claim_id = claim.id
                       LEFT JOIN vc_evidence AS evidence
                         ON evidence.organization_id = link.organization_id AND evidence.id = link.evidence_id
                       WHERE claim.organization_id = %s AND claim.evaluation_id = %s
                       ORDER BY claim.created_at, claim.id, evidence.observed_at DESC LIMIT 1000""",
                    (identity.organization_id, evaluation_id),
                )
                claim_rows = cursor.fetchall()
                cursor.execute(
                    """SELECT id, source_name, source_url, excerpt, observed_at, provenance, confidence
                       FROM vc_evidence WHERE organization_id = %s AND evaluation_id = %s
                       ORDER BY observed_at DESC LIMIT 500""",
                    (identity.organization_id, evaluation_id),
                )
                evidence_rows = cursor.fetchall()
                cursor.execute(
                    """SELECT outcome, rationale, decided_by, decided_at
                       FROM vc_ic_decisions WHERE organization_id = %s AND company_id = %s
                         AND (evaluation_id = %s OR evaluation_id IS NULL)
                       ORDER BY decided_at DESC LIMIT 100""",
                    (identity.organization_id, company_id, evaluation_id),
                )
                decision_rows = cursor.fetchall()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    claims_by_id: dict[str, dict] = {}
    for row in claim_rows:
        claim = claims_by_id.get(row[0])
        if claim is None:
            claim = {
                "claim_id": row[0], "claim_text": row[1], "source_kind": row[2],
                "status": row[3], "confidence": row[4], "evidence": [],
            }
            claims_by_id[row[0]] = claim
        if row[5] is not None:
            claim["evidence"].append({
                "evidence_id": row[5], "supporting_excerpt": row[6],
                "source_name": row[7], "source_url": row[8], "observed_at": row[9],
            })

    evaluation = {
        "evaluation_id": evaluation_row[1], "run_number": evaluation_row[2],
        "status": evaluation_row[3], "result": evaluation_row[4],
        "model_version": evaluation_row[5], "prompt_version": evaluation_row[6],
        "score_formula_version": evaluation_row[7], "created_at": evaluation_row[8],
        "completed_at": evaluation_row[9],
    }
    from api.exporting import build_ic_markdown

    markdown = build_ic_markdown(
        company_name=evaluation_row[0],
        evaluation=evaluation,
        claims=list(claims_by_id.values()),
        evidence=[
            {"evidence_id": row[0], "source_name": row[1], "source_url": row[2],
             "excerpt": row[3], "observed_at": row[4], "provenance": row[5], "confidence": row[6]}
            for row in evidence_rows
        ],
        decisions=[
            {"outcome": row[0], "rationale": row[1], "decided_by": row[2], "decided_at": row[3]}
            for row in decision_rows
        ],
    )
    if len(markdown.encode("utf-8")) > 2_000_000:
        raise HTTPException(status_code=413, detail="IC package exceeds the 2 MB export limit")
    slug = re.sub(r"[^a-z0-9]+", "-", evaluation_row[0].casefold()).strip("-")[:64] or company_id[:16]
    if format == "pdf":
        try:
            from api.exporting import build_ic_pdf
            content = build_ic_pdf(markdown)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=413, detail=str(exc)) from exc
        media_type, extension = "application/pdf", "pdf"
    else:
        content, media_type, extension = markdown.encode("utf-8"), "text/markdown", "md"
    filename = f"{slug}-run-{evaluation_row[2]}.{extension}"
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )

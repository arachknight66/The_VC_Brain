"""/api/v1 diligence routes."""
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


@router.post("/companies/{company_id}/notes", status_code=201)
def create_company_note(
    company_id: str,
    payload: CompanyNoteCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    _require_writer(request)
    if not idempotency_key or not re.fullmatch(r"[A-Za-z0-9._:-]{8,200}", idempotency_key):
        raise HTTPException(status_code=400, detail="A valid Idempotency-Key header is required")
    identity = _identity(request)
    fingerprint = hashlib.sha256(
        json.dumps({"company_id": company_id, "body": payload.body}, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM vc_companies WHERE organization_id = %s AND id = %s",
                    (identity.organization_id, company_id),
                )
                if not cursor.fetchone():
                    raise HTTPException(status_code=404, detail="Company not found")
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (f"{identity.organization_id}:note:{idempotency_key}",),
                )
                cursor.execute(
                    """SELECT id, company_id, body, created_by, created_at, request_fingerprint
                       FROM vc_company_notes WHERE organization_id = %s AND idempotency_key = %s""",
                    (identity.organization_id, idempotency_key),
                )
                row = cursor.fetchone()
                replayed = row is not None
                if row and row[5] != fingerprint:
                    raise HTTPException(status_code=409, detail="This Idempotency-Key was used for another note")
                if not row:
                    note_id = uuid.uuid4().hex
                    cursor.execute(
                        """INSERT INTO vc_company_notes
                             (id, organization_id, company_id, created_by, idempotency_key, request_fingerprint, body)
                           VALUES (%s, %s, %s, %s, %s, %s, %s)
                           RETURNING id, company_id, body, created_by, created_at""",
                        (note_id, identity.organization_id, company_id, identity.user_id,
                         idempotency_key, fingerprint, payload.body),
                    )
                    row = cursor.fetchone()
                    cursor.execute(
                        """INSERT INTO vc_audit_events
                             (id, organization_id, actor_user_id, action, metadata)
                           VALUES (%s, %s, %s, 'created company note', %s::jsonb)""",
                        (uuid.uuid4().hex, identity.organization_id, identity.user_id,
                         json.dumps({"note_id": row[0], "company_id": company_id})),
                    )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        "note": {"note_id": row[0], "company_id": row[1], "body": row[2],
                 "author_id": row[3], "created_at": row[4]},
        "replayed": replayed,
    }
@router.post("/companies/{company_id}/decisions", status_code=201)
def create_ic_decision(
    company_id: str,
    payload: IcDecisionCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    _require_writer(request)
    if not idempotency_key or not re.fullmatch(r"[A-Za-z0-9._:-]{8,200}", idempotency_key):
        raise HTTPException(status_code=400, detail="A valid Idempotency-Key header is required")
    identity = _identity(request)
    fingerprint = hashlib.sha256(
        json.dumps(
            {"company_id": company_id, **payload.model_dump()},
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM vc_companies WHERE organization_id = %s AND id = %s",
                    (identity.organization_id, company_id),
                )
                if not cursor.fetchone():
                    raise HTTPException(status_code=404, detail="Company not found")
                if payload.evaluation_id:
                    cursor.execute(
                        """SELECT id FROM vc_evaluations
                           WHERE organization_id = %s AND company_id = %s AND id = %s""",
                        (identity.organization_id, company_id, payload.evaluation_id),
                    )
                    if not cursor.fetchone():
                        raise HTTPException(status_code=404, detail="Evaluation not found for this company")
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (f"{identity.organization_id}:decision:{idempotency_key}",),
                )
                cursor.execute(
                    """SELECT id, company_id, evaluation_id, outcome, rationale, decided_by,
                              decided_at, request_fingerprint
                       FROM vc_ic_decisions WHERE organization_id = %s AND idempotency_key = %s""",
                    (identity.organization_id, idempotency_key),
                )
                row = cursor.fetchone()
                replayed = row is not None
                if row and row[7] != fingerprint:
                    raise HTTPException(status_code=409, detail="This Idempotency-Key was used for another IC decision")
                if not row:
                    decision_id = uuid.uuid4().hex
                    cursor.execute(
                        """INSERT INTO vc_ic_decisions
                             (id, organization_id, company_id, evaluation_id, outcome, rationale,
                              decided_by, idempotency_key, request_fingerprint)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                           RETURNING id, company_id, evaluation_id, outcome, rationale, decided_by, decided_at""",
                        (decision_id, identity.organization_id, company_id, payload.evaluation_id,
                         payload.outcome, payload.rationale, identity.user_id, idempotency_key, fingerprint),
                    )
                    row = cursor.fetchone()
                    cursor.execute(
                        """INSERT INTO vc_audit_events
                             (id, organization_id, actor_user_id, action, metadata)
                           VALUES (%s, %s, %s, 'recorded IC decision', %s::jsonb)""",
                        (uuid.uuid4().hex, identity.organization_id, identity.user_id,
                         json.dumps({"decision_id": row[0], "company_id": company_id,
                                     "evaluation_id": payload.evaluation_id, "outcome": payload.outcome})),
                    )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        "decision": {"decision_id": row[0], "company_id": row[1], "evaluation_id": row[2],
                     "outcome": row[3], "rationale": row[4], "decided_by": row[5], "decided_at": row[6]},
        "replayed": replayed,
    }
@router.put("/companies/{company_id}/rating")
def write_company_rating(
    company_id: str,
    payload: CompanyRatingWrite,
    request: Request,
) -> dict:
    """Create or update the current member's company rating with optimistic concurrency."""
    _require_writer(request)
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM vc_companies WHERE organization_id = %s AND id = %s",
                    (identity.organization_id, company_id),
                )
                if not cursor.fetchone():
                    raise HTTPException(status_code=404, detail="Company not found")
                cursor.execute(
                    """SELECT version FROM vc_company_ratings
                       WHERE organization_id = %s AND company_id = %s AND rater_user_id = %s""",
                    (identity.organization_id, company_id, identity.user_id),
                )
                current = cursor.fetchone()
                current_version = current[0] if current else 0
                if current_version != payload.expected_version:
                    raise HTTPException(
                        status_code=409,
                        detail={"message": "Your rating changed in another session", "current_version": current_version},
                    )
                rating_id = uuid.uuid4().hex
                if current is None:
                    cursor.execute(
                        """INSERT INTO vc_company_ratings
                             (id, organization_id, company_id, rater_user_id, score, rationale, version)
                           VALUES (%s, %s, %s, %s, %s, %s, 1)
                           ON CONFLICT (organization_id, company_id, rater_user_id) DO NOTHING
                           RETURNING id""",
                        (rating_id, identity.organization_id, company_id, identity.user_id,
                         payload.score, payload.rationale),
                    )
                    row = cursor.fetchone()
                else:
                    cursor.execute(
                        """UPDATE vc_company_ratings
                           SET score = %s, rationale = %s, version = version + 1, updated_at = now()
                           WHERE organization_id = %s AND company_id = %s AND rater_user_id = %s
                             AND version = %s
                           RETURNING id""",
                        (payload.score, payload.rationale, identity.organization_id, company_id,
                         identity.user_id, payload.expected_version),
                    )
                    row = cursor.fetchone()
                if not row:
                    cursor.execute(
                        """SELECT version FROM vc_company_ratings
                           WHERE organization_id = %s AND company_id = %s AND rater_user_id = %s""",
                        (identity.organization_id, company_id, identity.user_id),
                    )
                    latest = cursor.fetchone()
                    raise HTTPException(
                        status_code=409,
                        detail={"message": "Your rating changed in another session",
                                "current_version": latest[0] if latest else 0},
                    )
                cursor.execute(
                    """INSERT INTO vc_audit_events
                         (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'updated company rating', %s::jsonb)""",
                    (uuid.uuid4().hex, identity.organization_id, identity.user_id,
                     json.dumps({"company_id": company_id, "rating_id": row[0],
                                 "score": payload.score,
                                 "version": payload.expected_version + 1})),
                )
                cursor.execute(
                    """SELECT rating.id, rating.rater_user_id, user_row.display_name,
                              user_row.email, rating.score, rating.rationale, rating.version,
                              rating.updated_at
                       FROM vc_company_ratings AS rating
                       JOIN vc_users AS user_row ON user_row.id = rating.rater_user_id
                       WHERE rating.organization_id = %s AND rating.company_id = %s
                         AND rating.rater_user_id = %s""",
                    (identity.organization_id, company_id, identity.user_id),
                )
                saved = cursor.fetchone()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"rating": {
        "rating_id": saved[0], "rater_user_id": saved[1], "rater_name": saved[2],
        "rater_email": saved[3], "score": saved[4], "rationale": saved[5],
        "version": saved[6], "updated_at": saved[7],
    }}
@router.post("/companies/{company_id}/tasks", status_code=201)
def create_company_task(
    company_id: str,
    payload: CompanyTaskCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    _require_writer(request)
    if not idempotency_key or not re.fullmatch(r"[A-Za-z0-9._:-]{8,200}", idempotency_key):
        raise HTTPException(status_code=400, detail="A valid Idempotency-Key header is required")
    identity = _identity(request)
    fingerprint = hashlib.sha256(
        json.dumps({"company_id": company_id, **payload.model_dump(mode="json")}, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM vc_companies WHERE organization_id = %s AND id = %s",
                    (identity.organization_id, company_id),
                )
                if not cursor.fetchone():
                    raise HTTPException(status_code=404, detail="Company not found")
                _validate_task_assignee(cursor, identity.organization_id, payload.assigned_to)
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (f"{identity.organization_id}:task:{idempotency_key}",),
                )
                cursor.execute(
                    "SELECT id, request_fingerprint FROM vc_company_tasks WHERE organization_id = %s AND idempotency_key = %s",
                    (identity.organization_id, idempotency_key),
                )
                row = cursor.fetchone()
                replayed = row is not None
                if row and row[1] != fingerprint:
                    raise HTTPException(status_code=409, detail="This Idempotency-Key was used for another task")
                if not row:
                    task_id = uuid.uuid4().hex
                    cursor.execute(
                        """INSERT INTO vc_company_tasks
                             (id, organization_id, company_id, title, description, assigned_to,
                              created_by, updated_by, idempotency_key, request_fingerprint, due_at)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                        (task_id, identity.organization_id, company_id, payload.title, payload.description,
                         payload.assigned_to, identity.user_id, identity.user_id, idempotency_key, fingerprint,
                         payload.due_at),
                    )
                    row = cursor.fetchone()
                    cursor.execute(
                        """INSERT INTO vc_audit_events
                             (id, organization_id, actor_user_id, action, metadata)
                           VALUES (%s, %s, %s, 'created company task', %s::jsonb)""",
                        (uuid.uuid4().hex, identity.organization_id, identity.user_id,
                         json.dumps({"task_id": task_id, "company_id": company_id})),
                    )
                task = _load_task(cursor, identity.organization_id, row[0])
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"task": task, "replayed": replayed}
@router.patch("/companies/{company_id}/tasks/{task_id}")
def update_company_task(
    company_id: str,
    task_id: str,
    payload: CompanyTaskPatch,
    request: Request,
) -> dict:
    _require_writer(request)
    identity = _identity(request)
    changes = payload.model_dump(exclude={"expected_version"}, exclude_unset=True)
    allowed_columns = {
        "title": "title", "description": "description", "status": "status",
        "assigned_to": "assigned_to", "due_at": "due_at",
    }
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                if "assigned_to" in changes:
                    _validate_task_assignee(cursor, identity.organization_id, changes["assigned_to"])
                set_parts = [f"{allowed_columns[field]} = %s" for field in changes]
                params: list[object] = list(changes.values())
                set_parts.extend([
                    "updated_by = %s", "updated_at = now()", "version = version + 1",
                    "completed_at = CASE WHEN COALESCE(%s, status) = 'done' THEN COALESCE(completed_at, now()) ELSE NULL END",
                ])
                params.extend([
                    identity.user_id, changes.get("status"), identity.organization_id,
                    company_id, task_id, payload.expected_version,
                ])
                cursor.execute(
                    f"""UPDATE vc_company_tasks SET {', '.join(set_parts)}
                        WHERE organization_id = %s AND company_id = %s AND id = %s AND version = %s
                        RETURNING id""",
                    params,
                )
                row = cursor.fetchone()
                if not row:
                    cursor.execute(
                        "SELECT version FROM vc_company_tasks WHERE organization_id = %s AND company_id = %s AND id = %s",
                        (identity.organization_id, company_id, task_id),
                    )
                    current = cursor.fetchone()
                    if not current:
                        raise HTTPException(status_code=404, detail="Task not found")
                    current_task = _load_task(cursor, identity.organization_id, task_id)
                    raise HTTPException(
                        status_code=409,
                        detail={
                            "message": "Task changed in another session",
                            "current_version": current[0],
                            "current_task": current_task,
                        },
                    )
                cursor.execute(
                    """INSERT INTO vc_audit_events
                         (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'updated company task', %s::jsonb)""",
                    (uuid.uuid4().hex, identity.organization_id, identity.user_id,
                     json.dumps({"task_id": task_id, "company_id": company_id,
                                 "version": payload.expected_version + 1, "fields": sorted(changes)})),
                )
                task = _load_task(cursor, identity.organization_id, task_id)
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"task": task}

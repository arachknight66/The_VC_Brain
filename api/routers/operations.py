"""/api/v1 operations routes."""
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


@router.post("/organization-exports", status_code=202)
def enqueue_organization_export(
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    """Queue an administrator-only, tenant-scoped data and artifact export."""
    _require_admin(request)
    identity = _identity(request)
    if not idempotency_key or not re.fullmatch(r"[A-Za-z0-9._:-]{8,200}", idempotency_key):
        raise HTTPException(status_code=400, detail="A valid Idempotency-Key header is required")
    try:
        result = jobs.enqueue_organization_export(
            organization_id=identity.organization_id,
            user_id=identity.user_id,
            idempotency_key=idempotency_key,
        )
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RateLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=str(exc), headers={"Retry-After": str(exc.retry_after_seconds)}) from exc
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {**result, "status": "queued"}

@router.get("/organization-exports/{job_id}")
def get_organization_export_status(job_id: str, request: Request) -> dict:
    """Return tenant-scoped export status and an admin-only five-minute link."""
    _require_admin(request)
    identity = _identity(request)
    try:
        job = jobs.get_status(identity.organization_id, identity.user_id, job_id)
        if job.get("job_type") != "organization_export":
            raise JobNotFoundError("Organization export not found")
        result = jobs.get_organization_export(identity.organization_id, identity.user_id, job_id)
    except JobNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Organization export not found") from exc
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    response = {**job, **{key: value for key, value in result.items() if key != "object_key"}}
    response["download_url"] = None
    response["expires_in_seconds"] = None
    if result["status"] == "succeeded" and result.get("object_key"):
        try:
            response["download_url"] = SupabasePrivateStorage.from_environment().create_download_url(
                result["object_key"], expires_seconds=300,
            )
            response["expires_in_seconds"] = 300
        except PrivateStorageError as exc:
            raise HTTPException(status_code=503, detail="The private export link is temporarily unavailable") from exc
    return response

@router.get("/budgets")
def get_organization_budget(request: Request) -> dict:
    if _role(request) != "admin":
        raise HTTPException(status_code=403, detail="Only organization admins can view provider budgets")
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT daily_limit_usd, monthly_limit_usd, spending_enabled, storage_limit_bytes, updated_at
                       FROM vc_organization_budgets WHERE organization_id = %s""",
                    (identity.organization_id,),
                )
                row = cursor.fetchone()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not row:
        return {"daily_limit_usd": 0, "monthly_limit_usd": 0, "spending_enabled": False, "storage_limit_bytes": 0, "updated_at": None}
    return {"daily_limit_usd": row[0], "monthly_limit_usd": row[1], "spending_enabled": row[2], "storage_limit_bytes": row[3], "updated_at": row[4]}

@router.get("/operations/overview")
def get_operations_overview(request: Request) -> dict:
    if _role(request) != "admin":
        raise HTTPException(status_code=403, detail="Only organization admins can view operations usage")
    identity = _identity(request)
    try:
        return organization_operations_overview(identity.organization_id, identity.user_id)
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail="Operations overview is temporarily unavailable") from exc

@router.put("/budgets")
def update_organization_budget(payload: OrganizationBudgetUpdate, request: Request) -> dict:
    if _role(request) != "admin":
        raise HTTPException(status_code=403, detail="Only organization admins can configure provider budgets")
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """INSERT INTO vc_organization_budgets
                         (organization_id, daily_limit_usd, monthly_limit_usd, spending_enabled, storage_limit_bytes, updated_at)
                       VALUES (%s, %s, %s, %s, %s, now())
                       ON CONFLICT (organization_id) DO UPDATE SET
                         daily_limit_usd = EXCLUDED.daily_limit_usd,
                         monthly_limit_usd = EXCLUDED.monthly_limit_usd,
                         spending_enabled = EXCLUDED.spending_enabled,
                         storage_limit_bytes = EXCLUDED.storage_limit_bytes,
                         updated_at = now()
                       RETURNING daily_limit_usd, monthly_limit_usd, spending_enabled, storage_limit_bytes, updated_at""",
                    (identity.organization_id, payload.daily_limit_usd, payload.monthly_limit_usd, payload.spending_enabled, payload.storage_limit_bytes),
                )
                row = cursor.fetchone()
                cursor.execute(
                    """INSERT INTO vc_audit_events (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'updated organization provider budget', %s::jsonb)""",
                    (
                        uuid.uuid4().hex, identity.organization_id, identity.user_id,
                        json.dumps({
                            "daily_limit_usd": str(payload.daily_limit_usd),
                            "monthly_limit_usd": str(payload.monthly_limit_usd),
                            "spending_enabled": payload.spending_enabled,
                            "storage_limit_bytes": payload.storage_limit_bytes,
                        }),
                    ),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"daily_limit_usd": row[0], "monthly_limit_usd": row[1], "spending_enabled": row[2], "storage_limit_bytes": row[3], "updated_at": row[4]}

@router.get("/integrations/slack")
def get_slack_integration(request: Request) -> dict:
    if _role(request) != "admin":
        raise HTTPException(status_code=403, detail="Only organization admins can view integrations")
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT updated_at, last_delivery_at, last_error
                       FROM vc_slack_integrations WHERE organization_id = %s""",
                    (identity.organization_id,),
                )
                row = cursor.fetchone()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        "configured": row is not None,
        "updated_at": row[0] if row else None,
        "last_delivery_at": row[1] if row else None,
        "last_error": row[2] if row else None,
    }

@router.put("/integrations/slack")
def set_slack_integration(payload: SlackWebhookUpdate, request: Request) -> dict:
    if _role(request) != "admin":
        raise HTTPException(status_code=403, detail="Only organization admins can configure integrations")
    identity = _identity(request)
    try:
        encrypted_webhook = encrypt_webhook(payload.webhook_url)
    except NotificationConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """INSERT INTO vc_slack_integrations
                         (organization_id, encrypted_webhook, configured_by, created_at, updated_at, last_error)
                       VALUES (%s, %s, %s, now(), now(), NULL)
                       ON CONFLICT (organization_id) DO UPDATE SET
                         encrypted_webhook = EXCLUDED.encrypted_webhook,
                         configured_by = EXCLUDED.configured_by,
                         updated_at = now(), last_error = NULL""",
                    (identity.organization_id, encrypted_webhook, identity.user_id),
                )
                cursor.execute(
                    """INSERT INTO vc_audit_events (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'configured Slack notifications', '{}'::jsonb)""",
                    (uuid.uuid4().hex, identity.organization_id, identity.user_id),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"configured": True}

@router.delete("/integrations/slack", status_code=204)
def delete_slack_integration(request: Request) -> Response:
    if _role(request) != "admin":
        raise HTTPException(status_code=403, detail="Only organization admins can remove integrations")
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM vc_slack_integrations WHERE organization_id = %s RETURNING organization_id",
                    (identity.organization_id,),
                )
                if cursor.fetchone():
                    cursor.execute(
                        """UPDATE vc_notification_outbox
                           SET status = 'failed', last_error = 'integration_removed',
                               lease_owner = NULL, lease_expires_at = NULL
                           WHERE organization_id = %s AND provider = 'slack'
                             AND status IN ('queued', 'delivering')""",
                        (identity.organization_id,),
                    )
                    cursor.execute(
                        """INSERT INTO vc_audit_events (id, organization_id, actor_user_id, action, metadata)
                           VALUES (%s, %s, %s, 'removed Slack integration', '{}'::jsonb)""",
                        (uuid.uuid4().hex, identity.organization_id, identity.user_id),
                    )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(status_code=204)

@router.get("/notifications")
def list_notifications(request: Request) -> dict:
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT id, event_type, status, attempts, last_error, created_at, delivered_at
                       FROM vc_notification_outbox WHERE organization_id = %s
                       ORDER BY created_at DESC, id DESC LIMIT 30""",
                    (identity.organization_id,),
                )
                rows = cursor.fetchall()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"notifications": [
        {"notification_id": row[0], "event_type": row[1], "status": row[2],
         "attempts": row[3], "failure_code": row[4], "created_at": row[5],
         "delivered_at": row[6]}
        for row in rows
    ]}

@router.post("/notifications/{notification_id}/retry")
def retry_notification(notification_id: str, request: Request) -> dict:
    if _role(request) != "admin":
        raise HTTPException(status_code=403, detail="Only organization admins can retry notifications")
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """UPDATE vc_notification_outbox AS event
                       SET status = 'queued', attempts = 0, available_at = now(), last_error = NULL,
                           lease_owner = NULL, lease_expires_at = NULL
                       WHERE event.organization_id = %s AND event.id = %s
                         AND event.provider = 'slack' AND event.status = 'failed'
                         AND EXISTS (SELECT 1 FROM vc_slack_integrations AS integration
                                     WHERE integration.organization_id = event.organization_id)
                       RETURNING event.id""",
                    (identity.organization_id, notification_id),
                )
                row = cursor.fetchone()
                if not row:
                    raise HTTPException(status_code=409, detail="Notification is unavailable for retry")
                cursor.execute(
                    """INSERT INTO vc_audit_events (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'retried Slack notification', %s::jsonb)""",
                    (uuid.uuid4().hex, identity.organization_id, identity.user_id,
                     json.dumps({"notification_id": notification_id})),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"notification_id": row[0], "status": "queued"}

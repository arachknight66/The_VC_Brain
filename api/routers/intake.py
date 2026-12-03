"""/api/v1 intake routes."""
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


@router.post("/intake", response_model=IntakeAccepted, status_code=202)
def submit_intake(
    payload: IntakeRequest,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    _require_writer(request)
    if not idempotency_key or not re.fullmatch(r"[A-Za-z0-9._:-]{8,200}", idempotency_key):
        raise HTTPException(status_code=400, detail="A valid Idempotency-Key header is required")
    if payload.intent == "new_company" and payload.company_id:
        raise HTTPException(status_code=422, detail="company_id is not valid for a new company")
    if payload.intent != "new_company" and not payload.company_id:
        raise HTTPException(status_code=422, detail="company_id is required for this intake intent")
    identity = _identity(request)
    try:
        result = jobs.create_evaluation(
            organization_id=identity.organization_id,
            user_id=identity.user_id,
            idempotency_key=idempotency_key,
            request=payload.model_dump(),
        )
    except DuplicateCompanyError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": exc.code, "message": str(exc), "candidates": exc.candidates},
        ) from exc
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail={"code": "idempotency_conflict", "message": str(exc)}) from exc
    except RateLimitExceeded as exc:
        raise HTTPException(
            status_code=429,
            detail={"code": "intake_rate_limited", "message": str(exc)},
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from exc
    except JobNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    response.headers["Idempotency-Replayed"] = "true" if result["replayed"] else "false"
    return result

@router.post("/intake/upload", response_model=IntakeAccepted, status_code=202)
async def submit_artifact_intake(
    request: Request,
    response: Response,
    file: UploadFile = File(...),
    founder_name: str = Form(..., max_length=160),
    company_name: str = Form(..., max_length=200),
    external_processing_acknowledged: bool = Form(...),
    sector: str | None = Form(default=None, max_length=120),
    stage: str | None = Form(default=None, max_length=80),
    geography: str | None = Form(default=None, max_length=120),
    intent: Literal["new_company", "new_deck_version", "reevaluate"] = Form(default="new_company"),
    company_id: str | None = Form(default=None, max_length=200),
    confirmed_distinct_company: bool = Form(default=False),
    confirm_company_alias: bool = Form(default=False),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    """Save a private deck, persist extracted pages, then queue the normal evaluation job."""
    _require_writer(request)
    if not idempotency_key or not re.fullmatch(r"[A-Za-z0-9._:-]{8,200}", idempotency_key):
        raise HTTPException(status_code=400, detail="A valid Idempotency-Key header is required")
    try:
        content_length = int(request.headers.get("content-length", "0"))
    except ValueError:
        content_length = 0
    if content_length > MAX_ARTIFACT_BYTES + 256 * 1024:
        raise HTTPException(status_code=413, detail="Pitch files must be 10 MB or smaller")
    identity = _identity(request)
    try:
        jobs.assert_intake_capacity(
            organization_id=identity.organization_id,
            user_id=identity.user_id,
            idempotency_key=idempotency_key,
        )
    except RateLimitExceeded as exc:
        raise HTTPException(
            status_code=429, detail=str(exc), headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from exc
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    try:
        content = await file.read(MAX_ARTIFACT_BYTES + 1)
        document = await run_in_threadpool(
            extract_uploaded_document, file.filename or "", file.content_type or "", content,
        )
        payload = IntakeRequest(
            founder_name=founder_name,
            company_name=company_name,
            deck_text=document.deck_text,
            sector=sector,
            stage=stage,
            geography=geography,
            external_processing_acknowledged=external_processing_acknowledged,
            intent=intent,
            company_id=company_id,
            confirmed_distinct_company=confirmed_distinct_company,
            confirm_company_alias=confirm_company_alias,
        )
    except ArtifactExtractionBusy as exc:
        raise HTTPException(status_code=503, detail=str(exc), headers={"Retry-After": "30"}) from exc
    except ArtifactInputError as exc:
        raise HTTPException(status_code=422, detail={"code": "artifact_invalid", "message": str(exc)}) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors(include_url=False)) from exc

    try:
        storage = SupabasePrivateStorage.from_environment()
    except PrivateStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    object_digest = hashlib.sha256(json.dumps({
        "organization_id": identity.organization_id,
        "idempotency_key": idempotency_key,
        "artifact_sha256": document.sha256,
        "intake": payload.model_dump(),
    }, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    extension = ".pdf" if document.content_type == "application/pdf" else ".md" if document.content_type == "text/markdown" else ".txt"
    object_key = f"{hashlib.sha256(identity.organization_id.encode()).hexdigest()[:24]}/decks/{object_digest}{extension}"
    artifact_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"vcbrain-artifact:{identity.organization_id}:{object_digest}"))
    artifact = {
        "id": artifact_id,
        "object_key": object_key,
        "filename": document.filename[:255],
        "content_type": document.content_type,
        "byte_size": document.byte_size,
        "sha256": document.sha256,
        "pages": document.pages,
        "storage_fingerprint": object_digest,
    }

    try:
        reservation_status = jobs.reserve_artifact_storage(
            organization_id=identity.organization_id,
            user_id=identity.user_id,
            idempotency_key=idempotency_key,
            fingerprint=object_digest,
            byte_size=document.byte_size,
        )
    except ArtifactStorageIdempotencyConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "idempotency_conflict", "message": str(exc)}) from exc
    except ArtifactStorageQuotaExceeded as exc:
        raise HTTPException(status_code=507, detail={"code": "storage_quota_exceeded", "message": str(exc)}) from exc
    except ArtifactStorageUnavailable as exc:
        raise HTTPException(status_code=503, detail={"code": "storage_unavailable", "message": str(exc)}) from exc
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    if reservation_status not in {"reserved", "committed"}:
        raise HTTPException(
            status_code=409,
            detail={"code": "storage_reservation_recovery_pending", "message": "This upload is being recovered; retry with a new request key."},
        )
    try:
        jobs.set_artifact_storage_object_key(
            organization_id=identity.organization_id,
            user_id=identity.user_id,
            idempotency_key=idempotency_key,
            object_key=object_key,
        )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    try:
        storage.upload(object_key, content, document.content_type)
    except PrivateStorageError as exc:
        jobs.cancel_artifact_storage_reservation(organization_id=identity.organization_id, user_id=identity.user_id, idempotency_key=idempotency_key)
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    intake = payload.model_dump() | {
        "artifact": artifact,
    }
    try:
        result = jobs.create_evaluation(
            organization_id=identity.organization_id,
            user_id=identity.user_id,
            idempotency_key=idempotency_key,
            request=intake,
        )
    except DuplicateCompanyError as exc:
        jobs.cancel_artifact_storage_reservation(organization_id=identity.organization_id, user_id=identity.user_id, idempotency_key=idempotency_key)
        try:
            storage.delete(object_key)
        except PrivateStorageError:
            pass
        raise HTTPException(
            status_code=409,
            detail={"code": exc.code, "message": str(exc), "candidates": exc.candidates},
        ) from exc
    except IdempotencyConflictError as exc:
        jobs.cancel_artifact_storage_reservation(organization_id=identity.organization_id, user_id=identity.user_id, idempotency_key=idempotency_key)
        try:
            storage.delete(object_key)
        except PrivateStorageError:
            pass
        raise HTTPException(status_code=409, detail={"code": "idempotency_conflict", "message": str(exc)}) from exc
    except RateLimitExceeded as exc:
        jobs.cancel_artifact_storage_reservation(organization_id=identity.organization_id, user_id=identity.user_id, idempotency_key=idempotency_key)
        try:
            storage.delete(object_key)
        except PrivateStorageError:
            pass
        raise HTTPException(status_code=429, detail=str(exc), headers={"Retry-After": str(exc.retry_after_seconds)}) from exc
    except JobNotFoundError as exc:
        jobs.cancel_artifact_storage_reservation(organization_id=identity.organization_id, user_id=identity.user_id, idempotency_key=idempotency_key)
        try:
            storage.delete(object_key)
        except PrivateStorageError:
            pass
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        jobs.cancel_artifact_storage_reservation(organization_id=identity.organization_id, user_id=identity.user_id, idempotency_key=idempotency_key)
        try:
            storage.delete(object_key)
        except PrivateStorageError:
            pass
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except DatabaseUnavailable as exc:
        # Preserve the object if the commit outcome is uncertain; a cleanup job can reconcile it.
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    response.headers["Idempotency-Replayed"] = "true" if result["replayed"] else "false"
    return result

@router.get("/artifacts/{artifact_id}/pages")
def get_artifact_pages(artifact_id: str, request: Request) -> dict:
    """Return tenant-authorized page text in its original page order."""
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            artifact = connection.execute(
                "SELECT id FROM vc_artifacts WHERE organization_id=%s AND id=%s",
                (identity.organization_id, artifact_id),
            ).fetchone()
            if not artifact:
                raise HTTPException(status_code=404, detail="Artifact not found")
            rows = connection.execute(
                """SELECT page_number, extracted_text, extraction_method FROM vc_artifact_pages
                   WHERE organization_id=%s AND artifact_id=%s ORDER BY page_number""",
                (identity.organization_id, artifact_id),
            ).fetchall()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"artifact_id": artifact_id, "pages": [
        {"page_number": row[0], "text": row[1], "extraction_method": row[2]} for row in rows
    ]}

@router.get("/artifacts/{artifact_id}/download")
def get_artifact_download(artifact_id: str, request: Request) -> dict:
    """Issue a short-lived download link only after tenant-scoped artifact lookup."""
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            artifact = connection.execute(
                """SELECT object_key, original_filename FROM vc_artifacts
                   WHERE organization_id=%s AND id=%s AND artifact_type='pitch_deck'""",
                (identity.organization_id, artifact_id),
            ).fetchone()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not artifact:
        raise HTTPException(status_code=404, detail="Artifact not found")
    try:
        download_url = SupabasePrivateStorage.from_environment().create_download_url(artifact[0])
    except PrivateStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"download_url": download_url, "filename": artifact[1], "expires_in_seconds": 300}

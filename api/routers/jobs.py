"""/api/v1 jobs routes."""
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


@router.get("/jobs/{job_id}")
def get_job_status(job_id: str, request: Request) -> dict:
    identity = _identity(request)
    try:
        result = jobs.get_status(identity.organization_id, identity.user_id, job_id)
        if result.get("job_type") == "organization_export":
            _require_admin(request)
        return result
    except JobNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Job not found") from exc
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

@router.get("/jobs")
def list_recent_jobs(
    request: Request,
    limit: int = Query(20, ge=1, le=50),
) -> dict:
    identity = _identity(request)
    try:
        recent = jobs.list_recent(identity.organization_id, identity.user_id, limit)
        if _role(request) != "admin":
            recent = [job for job in recent if job.get("job_type") != "organization_export"]
        return {"jobs": recent}
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

@router.get("/jobs/{job_id}/events")
def get_job_events(
    job_id: str,
    request: Request,
    after: int = Query(0, ge=0),
) -> dict:
    identity = _identity(request)
    try:
        # Check the job before exposing its cursor stream.
        job = jobs.get_status(identity.organization_id, identity.user_id, job_id)
        if job.get("job_type") == "organization_export":
            _require_admin(request)
        events = jobs.get_events(identity.organization_id, identity.user_id, job_id, after)
        next_cursor = events[-1]["cursor"] if events else after
        return {"events": events, "next_cursor": next_cursor}
    except JobNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Job not found") from exc
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

@router.delete("/jobs/{job_id}", status_code=204)
def cancel_job(job_id: str, request: Request) -> Response:
    _require_writer(request)
    identity = _identity(request)
    try:
        current = jobs.get_status(identity.organization_id, identity.user_id, job_id)
        if current.get("job_type") == "organization_export":
            _require_admin(request)
        if not jobs.cancel(identity.organization_id, identity.user_id, job_id):
            # Distinguish missing from a completed job without leaking another tenant.
            raise HTTPException(status_code=409, detail="Job can no longer be cancelled")
    except JobNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Job not found") from exc
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(status_code=204)

@router.post("/jobs/{job_id}/retry", status_code=202)
def retry_job(job_id: str, request: Request) -> dict:
    _require_writer(request)
    identity = _identity(request)
    try:
        current = jobs.get_status(identity.organization_id, identity.user_id, job_id)
        if current.get("job_type") == "organization_export":
            _require_admin(request)
        if not jobs.retry(identity.organization_id, identity.user_id, job_id):
            if current["status"] not in {"awaiting_review", "partial", "failed"}:
                raise HTTPException(status_code=409, detail="Job is not waiting for an explicit retry")
            raise HTTPException(status_code=409, detail="The job has reached its retry limit")
        return jobs.get_status(identity.organization_id, identity.user_id, job_id)
    except JobNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Job not found") from exc
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

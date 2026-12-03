"""/api/v1 sourcing routes."""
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


@router.post("/scanners/run", response_model=SourcingScanAccepted, status_code=202)
def run_sourcing_scan(
    payload: SourcingScanRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    identity = _identity(request)
    _require_writer(request)
    if not idempotency_key or not re.fullmatch(r"[A-Za-z0-9._:-]{8,200}", idempotency_key):
        raise HTTPException(status_code=400, detail="A valid Idempotency-Key header is required")
    if any(source not in {"github", "arxiv", "producthunt", "accelerator", "x", "substack", "devpost", "linkedin"} for source in payload.sources):
        raise HTTPException(status_code=422, detail="Unsupported scanner source")
    try:
        result = jobs.enqueue_sourcing_preview(
            organization_id=identity.organization_id,
            user_id=identity.user_id,
            idempotency_key=idempotency_key,
            query=payload.query.strip(), sources=payload.sources, max_results=payload.max_results,
        )
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RateLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=str(exc), headers={"Retry-After": str(exc.retry_after_seconds)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"job_id": result["job_id"], "replayed": result["replayed"], "status": "queued"}

@router.get("/jobs/{job_id}/sourcing-preview", response_model=SourcingPreviewResult)
def get_sourcing_preview(job_id: str, request: Request) -> dict:
    identity = _identity(request)
    with tenant_connection(identity.organization_id, identity.user_id) as connection:
        with connection.cursor() as cursor:
            cursor.execute("""SELECT job.job_type, job.created_by, job.status,
                                      preview.preview_id, preview.signals, preview.errors, preview.usage
                               FROM vc_jobs AS job
                               LEFT JOIN vc_signal_previews AS preview
                                 ON preview.organization_id=job.organization_id AND preview.job_id=job.id
                                AND preview.actor_user_id=%s AND preview.expires_at>now()
                               WHERE job.organization_id=%s AND job.id=%s""",
                           (identity.user_id, identity.organization_id, job_id))
            row = cursor.fetchone()
    if not row or row[0] != "sourcing_preview" or row[1] != identity.user_id:
        raise HTTPException(status_code=404, detail="Sourcing preview not found")
    if row[3] is None:
        raise HTTPException(status_code=409, detail="Sourcing preview is not ready or has expired")
    return {"preview_id": row[3], "signals": row[4] or [], "errors": row[5] or {}, "usage": row[6] or {}}

@router.get("/signals")
def list_sourcing_signals(request: Request, limit: int = Query(100, ge=1, le=500)) -> dict:
    identity = _identity(request)
    with tenant_connection(identity.organization_id, identity.user_id) as connection:
        with connection.cursor() as cursor:
            cursor.execute("""SELECT id, source, external_id, title, source_url, query, score, observed_at,
                              status, summary, provider_payload, reviewed_by, reviewed_at,
                              promoted_company_id, promoted_evaluation_id, promoted_at
                              FROM vc_signals WHERE organization_id=%s
                              ORDER BY observed_at DESC, id LIMIT %s""",
                           (identity.organization_id, limit))
            rows = cursor.fetchall()
    return {"signals": [{"signal_id": r[0], "source": r[1], "external_id": r[2], "title": r[3],
                          "source_url": r[4], "query": r[5], "score": float(r[6]),
                          "observed_at": r[7].isoformat(), "status": r[8], "summary": r[9],
                          "raw_payload": r[10], "reviewed_by": r[11],
                          "reviewed_at": r[12].isoformat() if r[12] else None,
                          "promoted_company_id": r[13], "promoted_evaluation_id": r[14],
                          "promoted_at": r[15].isoformat() if r[15] else None} for r in rows]}

@router.post("/signals/review")
def review_sourcing_signals(payload: SourcingReviewBatch, request: Request) -> dict:
    identity = _identity(request)
    _require_writer(request)
    accepted, dismissed = set(payload.accepted_ids), set(payload.dismissed_ids)
    with tenant_connection(identity.organization_id, identity.user_id) as connection:
        with connection.cursor() as cursor:
            if payload.preview_id:
                cursor.execute("""SELECT signals FROM vc_signal_previews WHERE organization_id=%s AND preview_id=%s
                                  AND actor_user_id=%s AND expires_at>now() FOR UPDATE""",
                               (identity.organization_id, payload.preview_id, identity.user_id))
                preview = cursor.fetchone()
                if not preview:
                    raise HTTPException(status_code=404, detail="Signal preview expired or unavailable")
                # Persist only immutable server-generated preview contents.
                preview_signals = preview[0]
                ids = {str(item.get("signal_id", "")) for item in preview_signals}
                if not ids or accepted & dismissed or accepted | dismissed != ids:
                    raise HTTPException(status_code=422, detail="Every preview signal must have exactly one review outcome")
            else:
                # Stored queue reviews may only transition currently raw rows in this tenant.
                ids = accepted | dismissed
                cursor.execute("""SELECT id, source, external_id, title, source_url, query, score, observed_at,
                                  status, summary, provider_payload FROM vc_signals
                                  WHERE organization_id=%s AND id = ANY(%s) FOR UPDATE""",
                               (identity.organization_id, list(ids)))
                rows = cursor.fetchall()
                if {row[0] for row in rows} != ids:
                    raise HTTPException(status_code=409, detail="One or more stored signals are unavailable")
                if any(row[8] != "raw" for row in rows):
                    raise HTTPException(status_code=409, detail="One or more signals have already been reviewed")
                preview_signals = [dict(signal_id=r[0], source=r[1], external_id=r[2], title=r[3],
                                        source_url=r[4], query=r[5], score=float(r[6]),
                                        observed_at=r[7].isoformat(), status=r[8], summary=r[9], raw_payload=r[10])
                                   for r in rows]
            for raw in preview_signals:
                signal = Signal.from_dict(raw)
                outcome = "accepted" if signal.signal_id in accepted else "dismissed"
                external_id = signal.external_id or signal.signal_id
                cursor.execute("""SELECT id, status FROM vc_signals WHERE organization_id=%s
                                  AND (id=%s OR (source=%s AND external_id=%s)) FOR UPDATE""",
                               (identity.organization_id, signal.signal_id, signal.source, external_id))
                existing = cursor.fetchone()
                if existing:
                    stored_id, status = existing
                    if status not in {"raw", "accepted", "dismissed"}:
                        # Preserve imported/legacy workflow states; do not normalize them.
                        continue
                    cursor.execute("""UPDATE vc_signals SET status=%s, reviewed_by=%s, reviewed_at=now()
                                      WHERE organization_id=%s AND id=%s""",
                                   (outcome, identity.user_id, identity.organization_id, stored_id))
                else:
                    cursor.execute("""INSERT INTO vc_signals
                        (id, organization_id, source, external_id, title, source_url, query, score,
                         observed_at, status, summary, provider_payload, reviewed_by, reviewed_at)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,now())
                        ON CONFLICT (organization_id, source, external_id) DO NOTHING""",
                        (signal.signal_id, identity.organization_id, signal.source, signal.external_id or signal.signal_id,
                         signal.title, signal.source_url, signal.query, signal.score, signal.observed_at, outcome,
                         signal.summary, json.dumps(signal.raw_payload), identity.user_id))
            cursor.execute("""INSERT INTO vc_audit_events (id, organization_id, actor_user_id, action, metadata)
                              VALUES (%s,%s,%s,'reviewed sourcing signals',%s::jsonb)""",
                           (str(uuid.uuid4()), identity.organization_id, identity.user_id,
                            json.dumps({"accepted": len(accepted), "dismissed": len(dismissed)})))
            if payload.preview_id:
                cursor.execute("DELETE FROM vc_signal_previews WHERE organization_id=%s AND preview_id=%s",
                               (identity.organization_id, payload.preview_id))
    return {"accepted": len(accepted), "dismissed": len(dismissed)}

@router.post("/signals/{signal_id}/promote", response_model=SignalPromotionAccepted, status_code=202)
def promote_sourcing_signal(
    signal_id: str,
    payload: SignalPromotionRequest,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    """Start diligence from an accepted signal, preserving its sourced provenance."""
    _require_writer(request)
    if not idempotency_key or not re.fullmatch(r"[A-Za-z0-9._:-]{8,200}", idempotency_key):
        raise HTTPException(status_code=400, detail="A valid Idempotency-Key header is required")
    identity = _identity(request)
    promotion = {
        "founder_name": payload.founder_name or "Founder not identified",
        "company_name": payload.company_name,
        "deck_text": payload.context.strip(),
        "sector": None,
        "stage": None,
        "geography": None,
        "external_processing_acknowledged": True,
        "intent": "reevaluate" if payload.existing_company_id else "new_company",
        "company_id": payload.existing_company_id,
        "confirmed_distinct_company": payload.confirmed_distinct_company,
        "source_signal_id": signal_id,
    }
    try:
        result = jobs.create_evaluation(
            organization_id=identity.organization_id,
            user_id=identity.user_id,
            idempotency_key=idempotency_key,
            request=promotion,
        )
    except SignalAlreadyPromotedError as exc:
        raise HTTPException(status_code=409, detail={
            "code": "signal_already_promoted", "message": str(exc),
            "company_id": exc.company_id, "evaluation_id": exc.evaluation_id,
        }) from exc
    except SignalNotPromotableError as exc:
        raise HTTPException(status_code=409, detail={"code": "signal_not_accepted", "message": str(exc)}) from exc
    except DuplicateCompanyError as exc:
        raise HTTPException(status_code=409, detail={
            "code": exc.code, "message": str(exc), "candidates": exc.candidates,
        }) from exc
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail={"code": "idempotency_conflict", "message": str(exc)}) from exc
    except RateLimitExceeded as exc:
        raise HTTPException(
            status_code=429, detail={"code": "intake_rate_limited", "message": str(exc)},
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from exc
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    response.headers["Idempotency-Replayed"] = "true" if result["replayed"] else "false"
    return result

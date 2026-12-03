"""Versioned tenant-scoped API contracts."""
from __future__ import annotations

import base64
import hashlib
import json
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
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    ValidationError,
    field_validator,
    model_validator,
)
from starlette.concurrency import run_in_threadpool

from api import semantic_search
from api.artifacts import (
    MAX_ARTIFACT_BYTES,
    ArtifactExtractionBusy,
    ArtifactInputError,
    extract_uploaded_document,
)
from api.database import DatabaseUnavailable, list_user_organizations, tenant_connection
from api.jobs import (
    ArtifactStorageIdempotencyConflict,
    ArtifactStorageQuotaExceeded,
    ArtifactStorageUnavailable,
    DuplicateCompanyError,
    IdempotencyConflictError,
    JobNotFoundError,
    PostgresJobRepository,
    RateLimitExceeded,
    SignalAlreadyPromotedError,
    SignalNotPromotableError,
)
from api.notifications import (
    NotificationConfigurationError,
    encrypt_webhook,
    validate_slack_webhook,
)
from api.operations import organization_operations_overview
from api.private_storage import PrivateStorageError, SupabasePrivateStorage
from memory.signals import Signal
from utils.safe_urls import safe_public_http_url

router = APIRouter(prefix="/api/v1", tags=["v1"])
jobs = PostgresJobRepository()


@router.get("/organizations")
def get_organization_context(request: Request, organization_id: str | None = Query(default=None, alias="organizationId")) -> dict:
    """Resolve selectable organizations and current role for the signed-in user."""
    identity = _identity(request)
    try:
        organizations = list_user_organizations(identity)
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail="Organization service unavailable") from exc
    if not organizations:
        raise HTTPException(status_code=403, detail={"error": "no_membership", "organizations": []})
    if not organization_id and len(organizations) > 1:
        raise HTTPException(status_code=409, detail={
            "error": "organization_required",
            "organizations": [{"id": item["id"], "name": item["name"]} for item in organizations],
        })
    selected = next((item for item in organizations if item["id"] == organization_id), None) if organization_id else organizations[0]
    if selected is None:
        raise HTTPException(status_code=403, detail={"error": "membership_not_found", "organizations": []})
    public_organizations = [{key: item[key] for key in ("id", "name", "deleted_at", "purge_after", "deletion_status")} for item in organizations]
    return {
        "organization": {key: selected[key] for key in ("id", "name", "deleted_at", "purge_after", "deletion_status")},
        "organizations": public_organizations,
        "role": selected["role"],
    }


class SourcingScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=500)
    sources: list[str] = Field(min_length=1, max_length=8)
    max_results: int = Field(default=8, ge=1, le=50)
    persist: Literal[False] = False


class SourcingScanAccepted(BaseModel):
    job_id: str
    replayed: bool
    status: Literal["queued"]


class SourcingPreviewResult(BaseModel):
    preview_id: str
    signals: list[dict]
    errors: dict[str, str]
    usage: dict


class SemanticIndexRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entity_type: Literal["company", "evaluation"]
    evaluation_id: str | None = Field(default=None, min_length=1, max_length=200)
    external_processing_acknowledged: StrictBool

    @model_validator(mode="after")
    def validate_processing_and_entity(self):
        if not self.external_processing_acknowledged:
            raise ValueError("Acknowledge external embedding-provider processing before indexing")
        if self.entity_type == "evaluation" and not self.evaluation_id:
            raise ValueError("Choose the evaluation to index")
        if self.entity_type == "company" and self.evaluation_id:
            raise ValueError("An evaluation ID is only valid when indexing an evaluation")
        return self


class SemanticIndexAccepted(BaseModel):
    job_id: str
    replayed: bool
    status: Literal["queued"]


class SignalPromotionAccepted(BaseModel):
    company_id: str
    evaluation_id: str
    job_id: str
    replayed: bool


class SourcingReviewBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_id: str | None = Field(default=None, min_length=20, max_length=100)
    accepted_ids: list[str] = Field(max_length=100)
    dismissed_ids: list[str] = Field(max_length=100)

    @model_validator(mode="after")
    def disjoint_actions(self):
        if set(self.accepted_ids) & set(self.dismissed_ids):
            raise ValueError("A signal cannot be both accepted and dismissed")
        if self.preview_id is None and not (self.accepted_ids or self.dismissed_ids):
            raise ValueError("Stored signal review requires at least one signal ID")
        return self


class SignalPromotionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company_name: str = Field(min_length=1, max_length=200)
    existing_company_id: str | None = Field(default=None, max_length=200)
    founder_name: str | None = Field(default=None, max_length=160)
    context: str = Field(default="", max_length=5000)
    external_processing_acknowledged: StrictBool
    confirmed_distinct_company: StrictBool = False

    @field_validator("company_name")
    @classmethod
    def normalize_company_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Enter the company’s canonical name before promotion")
        return value

    @field_validator("founder_name")
    @classmethod
    def normalize_optional_founder(cls, value: str | None) -> str | None:
        normalized = " ".join(value.split()) if value else ""
        return normalized or None

    @model_validator(mode="after")
    def require_processing_acknowledgement(self):
        if not self.external_processing_acknowledged:
            raise ValueError("Acknowledge external AI/search provider processing before promoting")
        if self.confirmed_distinct_company and self.existing_company_id:
            raise ValueError("A distinct company decision cannot target an existing company")
        return self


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


class IntakeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    founder_name: str = Field(min_length=1, max_length=160)
    company_name: str = Field(min_length=1, max_length=200)
    deck_text: str = Field(min_length=1, max_length=1_000_000)
    sector: str | None = Field(default=None, max_length=120)
    stage: str | None = Field(default=None, max_length=80)
    geography: str | None = Field(default=None, max_length=120)
    external_processing_acknowledged: StrictBool
    intent: Literal["new_company", "new_deck_version", "reevaluate"] = "new_company"
    company_id: str | None = Field(default=None, max_length=200)
    confirmed_distinct_company: StrictBool = False
    confirm_company_alias: StrictBool = False

    @field_validator("founder_name", "company_name")
    @classmethod
    def names_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Value must not be blank")
        return value.strip()

    @field_validator("deck_text")
    @classmethod
    def deck_text_byte_limit(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 1_000_000:
            raise ValueError("Deck text exceeds the 1 MB intake limit")
        return value

    @model_validator(mode="after")
    def require_explicit_company_intent(self):
        if self.intent == "new_company" and self.company_id:
            raise ValueError("company_id is not valid for a new company")
        if self.intent != "new_company" and not self.company_id:
            raise ValueError("company_id is required for a new version or reevaluation")
        if self.confirmed_distinct_company and (self.intent != "new_company" or self.company_id):
            raise ValueError("A distinct-company decision is only valid for a new company")
        if self.confirm_company_alias and (self.intent != "new_deck_version" or not self.company_id):
            raise ValueError("A company alias can only be confirmed for a selected deck version")
        if not self.external_processing_acknowledged:
            raise ValueError("Acknowledge external AI/search provider processing before submitting")
        return self


class SignalReviewAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["accept", "dismiss"]
    note: str = Field(default="", max_length=1000)


class IntakeAccepted(BaseModel):
    company_id: str
    evaluation_id: str
    job_id: str
    replayed: bool


class InvitationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=5, max_length=320)
    role: Literal["member", "viewer"]

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", normalized):
            raise ValueError("A valid email address is required")
        return normalized


class InvitationAccept(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=30, max_length=200)


class MembershipRoleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["admin", "member", "viewer"]


class OrganizationBudgetUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    daily_limit_usd: Decimal = Field(ge=0, le=1_000_000)
    monthly_limit_usd: Decimal = Field(ge=0, le=10_000_000)
    spending_enabled: bool = False
    storage_limit_bytes: int = Field(default=0, ge=0, le=10_000_000_000_000)

    @model_validator(mode="after")
    def enabled_requires_limits(self):
        if self.spending_enabled and (self.daily_limit_usd <= 0 or self.monthly_limit_usd <= 0):
            raise ValueError("Both positive budget limits are required before spending is enabled")
        return self


class OrganizationDeletionConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmation: str = Field(min_length=1, max_length=200)


class SlackWebhookUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    webhook_url: str = Field(min_length=1, max_length=512)

    @field_validator("webhook_url")
    @classmethod
    def require_slack_webhook(cls, value: str) -> str:
        try:
            return validate_slack_webhook(value)
        except NotificationConfigurationError as exc:
            raise ValueError(str(exc)) from exc


class SavedSearchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    query: str = Field(max_length=240)
    filters: dict[str, str | int | float | bool] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def saved_search_name_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Saved search name must not be blank")
        return value.strip()

    @field_validator("filters")
    @classmethod
    def bound_saved_search_filters(cls, value: dict) -> dict:
        if len(value) > 12 or any(
            len(str(key)) > 80
            or len(str(item)) > 240
            or (isinstance(item, float) and not math.isfinite(item))
            for key, item in value.items()
        ):
            raise ValueError("Saved search filters are too large")
        return value


class DecisionScenarioWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    assumptions: dict[str, int | float | str | bool] = Field(min_length=1, max_length=12)
    company_ids: list[str] = Field(default_factory=list, max_length=4)
    expected_version: int | None = Field(default=None, ge=1)

    @field_validator("name")
    @classmethod
    def scenario_name_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Scenario name must not be blank")
        return value.strip()

    @field_validator("assumptions")
    @classmethod
    def validate_scenario_assumptions(cls, value: dict) -> dict:
        if any(len(str(key)) > 80 or len(str(item)) > 240 or
               (isinstance(item, float) and not math.isfinite(item)) for key, item in value.items()):
            raise ValueError("Scenario assumptions are too large")
        return value

    @field_validator("company_ids")
    @classmethod
    def unique_scenario_companies(cls, value: list[str]) -> list[str]:
        normalized = [item.strip() for item in value]
        if any(not item or len(item) > 200 for item in normalized) or len(set(normalized)) != len(normalized):
            raise ValueError("Scenario company IDs must be unique and non-blank")
        return normalized


class WatchlistCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company_id: str = Field(min_length=1, max_length=200)


class CompanyNoteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str = Field(min_length=1, max_length=10000)

    @field_validator("body")
    @classmethod
    def note_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A note cannot be blank")
        return value.strip()


class TrackedMetricCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    unit: str = Field(min_length=1, max_length=32)
    threshold_direction: Literal["above", "below"]
    threshold_value: Decimal = Field(gt=Decimal("-1e16"), lt=Decimal("1e16"))

    @field_validator("name", "unit")
    @classmethod
    def trim_metric_labels(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Metric name and unit cannot be blank")
        return cleaned

    @field_validator("threshold_value")
    @classmethod
    def finite_threshold(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value.as_tuple().exponent < -8:
            raise ValueError("Threshold must be finite with at most eight decimal places")
        return value


class MetricObservationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: Decimal = Field(gt=Decimal("-1e16"), lt=Decimal("1e16"))
    observed_on: date
    evidence_id: str = Field(min_length=1, max_length=200)
    supporting_excerpt: str = Field(min_length=1, max_length=4000)

    @field_validator("value")
    @classmethod
    def finite_observation(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value.as_tuple().exponent < -8:
            raise ValueError("Metric value must be finite with at most eight decimal places")
        return value

    @field_validator("supporting_excerpt")
    @classmethod
    def trim_observation_excerpt(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("A supporting evidence excerpt is required")
        return cleaned


class MetricObservationReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["accepted", "rejected"]
    note: str = Field(default="", max_length=1000)


class IcDecisionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: Literal["invest", "pass", "continue_diligence", "defer"]
    rationale: str = Field(min_length=1, max_length=10000)
    evaluation_id: str | None = Field(default=None, max_length=200)

    @field_validator("rationale")
    @classmethod
    def rationale_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A decision requires a rationale")
        return value.strip()


class CompanyRatingWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=0)
    score: int = Field(ge=1, le=5)
    rationale: str = Field(default="", max_length=3000)

    @field_validator("rationale")
    @classmethod
    def trim_rating_rationale(cls, value: str) -> str:
        return value.strip()


class CompanyStagePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    pipeline_stage: str | None = Field(default=None, max_length=100)

    @field_validator("pipeline_stage")
    @classmethod
    def normalize_company_stage(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None

    @model_validator(mode="after")
    def require_stage_field(self):
        if "pipeline_stage" not in self.model_fields_set:
            raise ValueError("A pipeline_stage value is required; use null to clear it")
        return self


class CompanyTaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    assigned_to: str | None = Field(default=None, min_length=1, max_length=200)
    due_at: datetime | None = None

    @field_validator("title")
    @classmethod
    def task_title_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A task title cannot be blank")
        return value.strip()

    @field_validator("due_at")
    @classmethod
    def due_at_requires_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("Task due dates must include a timezone")
        return value


class CompanyTaskPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    title: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    status: Literal["open", "in_progress", "blocked", "done"] | None = None
    assigned_to: str | None = Field(default=None, max_length=200)
    due_at: datetime | None = None

    @field_validator("title")
    @classmethod
    def patched_task_title_not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("A task title cannot be blank")
        return value.strip() if value is not None else value

    @field_validator("due_at")
    @classmethod
    def patched_due_at_requires_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("Task due dates must include a timezone")
        return value

    @model_validator(mode="after")
    def require_task_patch(self):
        changes = self.model_fields_set - {"expected_version"}
        if not changes:
            raise ValueError("At least one task field is required")
        if "title" in changes and self.title is None:
            raise ValueError("Task title cannot be null")
        if "description" in changes and self.description is None:
            raise ValueError("Task description cannot be null; use an empty string to clear it")
        if "status" in changes and self.status is None:
            raise ValueError("Task status cannot be null")
        return self


def _identity(request: Request):
    identity = getattr(request.state, "identity", None)
    if identity is None:
        raise HTTPException(status_code=401, detail="Identity assertion required")
    return identity


def _role(request: Request) -> str:
    return getattr(request.state, "role", "")


def _require_writer(request: Request) -> None:
    if _role(request) not in {"admin", "member"}:
        raise HTTPException(status_code=403, detail="Viewer access is read-only")


def _require_admin(request: Request) -> None:
    if _role(request) != "admin":
        raise HTTPException(status_code=403, detail="Organization administrator access is required")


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


def _validate_task_assignee(cursor, organization_id: str, assigned_to: str | None) -> None:
    if assigned_to is None:
        return
    cursor.execute(
        "SELECT 1 FROM vc_memberships WHERE organization_id = %s AND user_id = %s AND revoked_at IS NULL",
        (organization_id, assigned_to),
    )
    if not cursor.fetchone():
        raise HTTPException(status_code=422, detail="Task assignee must be an active member of this organization")


def _load_task(cursor, organization_id: str, task_id: str) -> dict:
    cursor.execute(
        """SELECT task.id, task.company_id, task.title, task.description, task.status,
                  CASE WHEN active_member.user_id IS NULL THEN NULL ELSE task.assigned_to END,
                  assignee.display_name, assignee.email, task.due_at, task.version,
                  task.created_by, task.updated_by, task.created_at, task.updated_at, task.completed_at
           FROM vc_company_tasks AS task
           LEFT JOIN vc_memberships AS active_member
             ON active_member.organization_id = task.organization_id
            AND active_member.user_id = task.assigned_to AND active_member.revoked_at IS NULL
           LEFT JOIN vc_users AS assignee ON assignee.id = active_member.user_id
           WHERE task.organization_id = %s AND task.id = %s""",
        (organization_id, task_id),
    )
    row = cursor.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Task not found")
    return {
        "task_id": row[0], "company_id": row[1], "title": row[2], "description": row[3],
        "status": row[4], "assigned_to": row[5], "assignee_name": row[6],
        "assignee_email": row[7], "due_at": row[8], "version": row[9],
        "created_by": row[10], "updated_by": row[11], "created_at": row[12],
        "updated_at": row[13], "completed_at": row[14],
    }


@router.get("/organization")
def get_organization_lifecycle(request: Request) -> dict:
    """Return deletion status while preserving a narrow administrator recovery path."""
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT organization.name, organization.deleted_at, organization.purge_after,
                              organization.deletion_status, membership.role, lower(user_row.email),
                              purge_job.id, purge_job.status, purge_job.available_at,
                              purge_job.attempt_count, purge_job.failure_code, purge_job.failure_detail
                       FROM vc_organizations AS organization
                       JOIN vc_memberships AS membership ON membership.organization_id=organization.id
                       JOIN vc_users AS user_row ON user_row.id=membership.user_id
                       LEFT JOIN vc_jobs AS purge_job
                         ON purge_job.organization_id=organization.id
                        AND purge_job.idempotency_key='organization-deletion-purge'
                        AND organization.deletion_status='pending'
                       WHERE organization.id=%s AND membership.user_id=%s AND membership.revoked_at IS NULL""",
                    (identity.organization_id, identity.user_id),
                )
                row = cursor.fetchone()
        if not row or row[5] != identity.email or row[4] != _role(request):
            raise HTTPException(status_code=403, detail="Organization membership is no longer active")
        if row[3] == "pending" and row[4] != "admin":
            raise HTTPException(status_code=423, detail="This organization is read-only while deletion is pending")
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    purge_job = None
    if row[6] is not None:
        purge_job = {
            "job_id": row[6], "status": row[7], "available_at": row[8],
            "attempt_count": row[9], "failure_code": row[10], "failure_detail": row[11],
        }
    return {"organization_id": identity.organization_id, "name": row[0], "deleted_at": row[1],
            "purge_after": row[2], "deletion_status": row[3], "role": row[4], "purge_job": purge_job}


@router.delete("/organization")
def request_organization_deletion(payload: OrganizationDeletionConfirmation, request: Request) -> dict:
    """Immediately tombstone the organization and schedule a durable seven-day purge."""
    _require_admin(request)
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT organization.name, organization.deleted_at, organization.purge_after,
                              membership.role, lower(user_row.email)
                       FROM vc_organizations AS organization
                       JOIN vc_memberships AS membership ON membership.organization_id=organization.id
                       JOIN vc_users AS user_row ON user_row.id=membership.user_id
                       WHERE organization.id=%s AND membership.user_id=%s AND membership.revoked_at IS NULL
                       FOR UPDATE OF organization""",
                    (identity.organization_id, identity.user_id),
                )
                current = cursor.fetchone()
                if not current or current[4] != identity.email:
                    raise HTTPException(status_code=403, detail="Organization membership is no longer active")
                if current[3] != "admin" or _role(request) != "admin":
                    raise HTTPException(status_code=403, detail="Organization administrator access is required")
                if payload.confirmation != current[0]:
                    raise HTTPException(status_code=400, detail="Type the exact organization name to confirm deletion")
                if current[1] is not None:
                    if current[2] is not None:
                        cursor.execute("SELECT now() < %s", (current[2],))
                        recoverable = cursor.fetchone()[0]
                        if not recoverable:
                            raise HTTPException(status_code=409, detail="The recovery window has ended and deletion is being finalized")
                    return {"organization_id": identity.organization_id, "deleted_at": current[1],
                            "purge_after": current[2], "deletion_status": "pending"}

                cursor.execute(
                    """UPDATE vc_organizations
                       SET deleted_at=now(), purge_after=now()+interval '7 days',
                           deletion_status='pending', deletion_requested_by=%s
                       WHERE id=%s RETURNING deleted_at,purge_after""",
                    (identity.user_id, identity.organization_id),
                )
                deleted_at, purge_after = cursor.fetchone()
                cursor.execute(
                    """UPDATE vc_jobs SET status='cancelled', completed_at=now(),
                              failure_code='organization_deletion_requested',
                              failure_detail='The organization was scheduled for deletion.',
                              lease_owner=NULL, lease_expires_at=NULL, heartbeat_at=NULL,
                              fencing_token=fencing_token+1
                       WHERE organization_id=%s AND job_type<>'organization_deletion_purge'
                         AND status IN ('queued','running','awaiting_review')""",
                    (identity.organization_id,),
                )
                cursor.execute(
                    """UPDATE vc_notification_outbox SET status='failed',
                              last_error='Organization deletion was requested'
                       WHERE organization_id=%s AND status IN ('queued','delivering')""",
                    (identity.organization_id,),
                )
                job_id = str(uuid.uuid4())
                cursor.execute(
                    """INSERT INTO vc_jobs
                         (id,organization_id,job_type,idempotency_key,status,payload,max_attempts,available_at,created_by)
                       VALUES (%s,%s,'organization_deletion_purge','organization-deletion-purge','queued',
                               %s::jsonb,2147483647,%s,%s)
                       ON CONFLICT (organization_id,idempotency_key) DO UPDATE SET
                         status='queued',payload=EXCLUDED.payload,max_attempts=EXCLUDED.max_attempts,
                         available_at=EXCLUDED.available_at,attempt_count=0,completed_at=NULL,
                         failure_code=NULL,failure_detail=NULL,lease_owner=NULL,lease_expires_at=NULL,
                         fencing_token=vc_jobs.fencing_token+1
                       RETURNING id""",
                    (job_id, identity.organization_id, json.dumps({"organization_id": identity.organization_id}),
                     purge_after, identity.user_id),
                )
                job_id = cursor.fetchone()[0]
                cursor.execute(
                    """INSERT INTO vc_audit_events(id,organization_id,actor_user_id,action,metadata)
                       VALUES (%s,%s,%s,'organization.deletion_requested',%s::jsonb)""",
                    (str(uuid.uuid4()), identity.organization_id, identity.user_id,
                     json.dumps({"purge_after": purge_after.isoformat(), "job_id": job_id})),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"organization_id": identity.organization_id, "deleted_at": deleted_at,
            "purge_after": purge_after, "deletion_status": "pending",
            "purge_job": {"job_id": job_id, "status": "queued", "available_at": purge_after,
                          "attempt_count": 0, "failure_code": None, "failure_detail": None}}


@router.post("/organization/restore")
def restore_organization(request: Request) -> dict:
    """Restore a deletion-pending organization before its seven-day deadline."""
    _require_admin(request)
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT organization.deleted_at, organization.purge_after,
                              organization.deletion_status, membership.role, lower(user_row.email)
                       FROM vc_organizations AS organization
                       JOIN vc_memberships AS membership ON membership.organization_id=organization.id
                       JOIN vc_users AS user_row ON user_row.id=membership.user_id
                       WHERE organization.id=%s AND membership.user_id=%s AND membership.revoked_at IS NULL
                       FOR UPDATE OF organization""",
                    (identity.organization_id, identity.user_id),
                )
                current = cursor.fetchone()
                if not current or current[4] != identity.email:
                    raise HTTPException(status_code=403, detail="Organization membership is no longer active")
                if current[3] != "admin" or _role(request) != "admin":
                    raise HTTPException(status_code=403, detail="Organization administrator access is required")
                if current[2] != "pending" or current[1] is None:
                    raise HTTPException(status_code=409, detail="This organization has no pending deletion")
                cursor.execute(
                    """UPDATE vc_organizations SET deleted_at=NULL,purge_after=NULL,
                              deletion_status='active',deletion_requested_by=NULL
                       WHERE id=%s AND deletion_status='pending' AND purge_after>now()
                       RETURNING deleted_at,purge_after""",
                    (identity.organization_id,),
                )
                restored = cursor.fetchone()
                if not restored:
                    raise HTTPException(status_code=409, detail="The seven-day recovery window has ended")
                cursor.execute(
                    """UPDATE vc_jobs SET status='cancelled',completed_at=now(),
                              failure_code='organization_restored',failure_detail='The organization was restored.',
                              lease_owner=NULL,lease_expires_at=NULL,fencing_token=fencing_token+1
                       WHERE organization_id=%s AND job_type='organization_deletion_purge'
                         AND status IN ('queued','running','awaiting_review')""",
                    (identity.organization_id,),
                )
                cursor.execute(
                    """INSERT INTO vc_audit_events(id,organization_id,actor_user_id,action,metadata)
                       VALUES (%s,%s,%s,'organization.restored','{}'::jsonb)""",
                    (str(uuid.uuid4()), identity.organization_id, identity.user_id),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"organization_id": identity.organization_id, "deleted_at": None,
            "purge_after": None, "deletion_status": "active"}


@router.get("/me")
def get_current_context(request: Request) -> dict:
    identity = _identity(request)
    return {
        "user_id": identity.user_id,
        "email": identity.email,
        "organization_id": identity.organization_id,
        "role": _role(request),
    }


@router.get("/members")
def list_organization_members(request: Request) -> dict:
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT user_row.id, user_row.display_name, user_row.email, membership.role
                       FROM vc_memberships AS membership
                       JOIN vc_users AS user_row ON user_row.id = membership.user_id
                       WHERE membership.organization_id = %s AND membership.revoked_at IS NULL
                       ORDER BY user_row.display_name, user_row.email""",
                    (identity.organization_id,),
                )
                rows = cursor.fetchall()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"members": [
        {"user_id": row[0], "display_name": row[1], "email": row[2], "role": row[3]}
        for row in rows
    ]}


@router.get("/invitations")
def list_organization_invitations(request: Request) -> dict:
    _require_admin(request)
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT id, invited_email, role, expires_at, accepted_at, revoked_at, created_at
                       FROM vc_invitations WHERE organization_id = %s
                       ORDER BY created_at DESC, id""",
                    (identity.organization_id,),
                )
                rows = cursor.fetchall()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"invitations": [
        {
            "invitation_id": row[0], "email": row[1], "role": row[2], "expires_at": row[3],
            "accepted_at": row[4], "revoked_at": row[5], "created_at": row[6],
            "status": "accepted" if row[4] else "revoked" if row[5] else "expired" if row[3] <= datetime.now(row[3].tzinfo) else "pending",
        }
        for row in rows
    ]}


@router.delete("/invitations/{invitation_id}")
def revoke_organization_invitation(invitation_id: str, request: Request) -> dict:
    _require_admin(request)
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """UPDATE vc_invitations SET revoked_at = now()
                       WHERE organization_id = %s AND id = %s AND accepted_at IS NULL AND revoked_at IS NULL
                       RETURNING invited_email, role""",
                    (identity.organization_id, invitation_id),
                )
                invitation = cursor.fetchone()
                if invitation is None:
                    raise HTTPException(status_code=404, detail="Pending organization invitation not found")
                cursor.execute(
                    """INSERT INTO vc_audit_events (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'revoked organization invitation', %s::jsonb)""",
                    (uuid.uuid4().hex, identity.organization_id, identity.user_id,
                     json.dumps({"invited_email": invitation[0], "role": invitation[1]})),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"invitation_id": invitation_id, "status": "revoked"}


def _lock_organization(cursor, organization_id: str) -> None:
    cursor.execute("SELECT id FROM vc_organizations WHERE id = %s FOR UPDATE", (organization_id,))
    if cursor.fetchone() is None:
        raise HTTPException(status_code=404, detail="Organization not found")


def _prevent_last_admin_loss(cursor, organization_id: str, current_role: str, next_role: str | None) -> None:
    if current_role != "admin" or next_role == "admin":
        return
    cursor.execute(
        """SELECT count(*) FROM vc_memberships
           WHERE organization_id = %s AND role = 'admin' AND revoked_at IS NULL""",
        (organization_id,),
    )
    if cursor.fetchone()[0] <= 1:
        raise HTTPException(status_code=409, detail="Promote another active member to admin before removing or demoting the last administrator")


@router.patch("/members/{user_id}")
def update_organization_member(user_id: str, payload: MembershipRoleUpdate, request: Request) -> dict:
    _require_admin(request)
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                _lock_organization(cursor, identity.organization_id)
                cursor.execute(
                    """SELECT role FROM vc_memberships
                       WHERE organization_id = %s AND user_id = %s AND revoked_at IS NULL FOR UPDATE""",
                    (identity.organization_id, user_id),
                )
                member = cursor.fetchone()
                if member is None:
                    raise HTTPException(status_code=404, detail="Active organization member not found")
                current_role = member[0]
                _prevent_last_admin_loss(cursor, identity.organization_id, current_role, payload.role)
                cursor.execute(
                    """UPDATE vc_memberships SET role = %s
                       WHERE organization_id = %s AND user_id = %s AND revoked_at IS NULL""",
                    (payload.role, identity.organization_id, user_id),
                )
                cursor.execute(
                    """INSERT INTO vc_audit_events (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'changed organization member role', %s::jsonb)""",
                    (uuid.uuid4().hex, identity.organization_id, identity.user_id,
                     json.dumps({"target_user_id": user_id, "from_role": current_role, "to_role": payload.role})),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"user_id": user_id, "role": payload.role}


@router.delete("/members/{user_id}")
def remove_organization_member(user_id: str, request: Request) -> dict:
    _require_admin(request)
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                _lock_organization(cursor, identity.organization_id)
                cursor.execute(
                    """SELECT role FROM vc_memberships
                       WHERE organization_id = %s AND user_id = %s AND revoked_at IS NULL FOR UPDATE""",
                    (identity.organization_id, user_id),
                )
                member = cursor.fetchone()
                if member is None:
                    raise HTTPException(status_code=404, detail="Active organization member not found")
                _prevent_last_admin_loss(cursor, identity.organization_id, member[0], None)
                cursor.execute(
                    """UPDATE vc_company_tasks SET assigned_to = NULL, updated_by = %s,
                              updated_at = now(), version = version + 1
                       WHERE organization_id = %s AND assigned_to = %s""",
                    (identity.user_id, identity.organization_id, user_id),
                )
                cursor.execute(
                    """UPDATE vc_memberships SET revoked_at = now()
                       WHERE organization_id = %s AND user_id = %s AND revoked_at IS NULL""",
                    (identity.organization_id, user_id),
                )
                cursor.execute(
                    """INSERT INTO vc_audit_events (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'revoked organization membership', %s::jsonb)""",
                    (uuid.uuid4().hex, identity.organization_id, identity.user_id,
                     json.dumps({"target_user_id": user_id, "role": member[0]})),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"user_id": user_id, "status": "revoked"}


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


@router.post("/invitations", status_code=201)
def create_invitation(payload: InvitationCreate, request: Request) -> dict:
    if _role(request) != "admin":
        raise HTTPException(status_code=403, detail="Only organization admins can invite members")
    identity = _identity(request)
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    invitation_id = uuid.uuid4().hex
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """INSERT INTO vc_invitations
                         (id, organization_id, invited_email, role, token_hash, invited_by, expires_at)
                       VALUES (%s, %s, %s, %s, %s, %s, now() + interval '7 days')
                       RETURNING expires_at""",
                    (invitation_id, identity.organization_id, payload.email, payload.role, token_hash, identity.user_id),
                )
                expires_at = cursor.fetchone()[0]
                cursor.execute(
                    """INSERT INTO vc_audit_events
                         (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'created organization invitation', %s::jsonb)""",
                    (
                        uuid.uuid4().hex,
                        identity.organization_id,
                        identity.user_id,
                        json.dumps({"invited_email": payload.email, "role": payload.role}),
                    ),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    base_url = os.getenv("VC_BRAIN_WEB_BASE_URL", "").strip().rstrip("/")
    invite_path = f"/accept-invitation?organizationId={identity.organization_id}&token={token}"
    return {
        "invitation_id": invitation_id,
        "email": payload.email,
        "role": payload.role,
        "expires_at": expires_at,
        "invite_url": f"{base_url}{invite_path}" if base_url else invite_path,
        "token": token,
    }


@router.post("/invitations/accept")
def accept_invitation(payload: InvitationAccept, request: Request) -> dict:
    identity = _identity(request)
    token_hash = hashlib.sha256(payload.token.encode("utf-8")).hexdigest()
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT id, role FROM vc_invitations
                       WHERE organization_id = %s AND token_hash = %s
                         AND lower(invited_email) = %s AND accepted_at IS NULL
                         AND revoked_at IS NULL AND expires_at > now()
                       FOR UPDATE""",
                    (identity.organization_id, token_hash, identity.email),
                )
                invitation = cursor.fetchone()
                if not invitation:
                    raise HTTPException(status_code=400, detail="Invitation is invalid, expired, revoked, or for another account")
                cursor.execute(
                    """INSERT INTO vc_users (id, email, display_name)
                       VALUES (%s, %s, %s)
                       ON CONFLICT (id) DO UPDATE SET email = EXCLUDED.email""",
                    (identity.user_id, identity.email, identity.email.split("@", 1)[0]),
                )
                cursor.execute(
                    """INSERT INTO vc_memberships (id, organization_id, user_id, role)
                       VALUES (%s, %s, %s, %s)
                       ON CONFLICT (organization_id, user_id) DO UPDATE
                         SET role = EXCLUDED.role, revoked_at = NULL
                         WHERE vc_memberships.revoked_at IS NOT NULL
                       RETURNING role""",
                    (f"{identity.organization_id}:{identity.user_id}", identity.organization_id, identity.user_id, invitation[1]),
                )
                membership = cursor.fetchone()
                if membership is None:
                    cursor.execute(
                        "SELECT role FROM vc_memberships WHERE organization_id = %s AND user_id = %s AND revoked_at IS NULL",
                        (identity.organization_id, identity.user_id),
                    )
                    membership = cursor.fetchone()
                if membership is None:
                    raise HTTPException(status_code=503, detail="Membership could not be confirmed")
                cursor.execute(
                    """UPDATE vc_invitations SET accepted_at = now()
                       WHERE id = %s AND accepted_at IS NULL""",
                    (invitation[0],),
                )
                cursor.execute(
                    """INSERT INTO vc_audit_events
                         (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'accepted organization invitation', '{}'::jsonb)""",
                    (uuid.uuid4().hex, identity.organization_id, identity.user_id),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"organization_id": identity.organization_id, "role": membership[0], "status": "accepted"}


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


def _decode_cursor(cursor: str | None) -> tuple[datetime | None, str | None]:
    if not cursor:
        return None, None
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        data = json.loads(raw)
        stamp, company_id = data["updated_at"], data["id"]
        if not isinstance(stamp, str) or not isinstance(company_id, str):
            raise ValueError
        parsed_time = datetime.fromisoformat(stamp)
        if parsed_time.tzinfo is None:
            raise ValueError
        return parsed_time, company_id
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid search cursor") from exc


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
    sql_query = f"""SELECT id, name, website_url, sector, stage, geography, updated_at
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
             "stage": row[4], "geography": row[5], "updated_at": row[6]}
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


@router.get("/saved-searches")
def list_saved_searches(request: Request) -> dict:
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT id, name, query, filters, created_at, updated_at
                       FROM vc_saved_searches WHERE organization_id = %s
                       ORDER BY updated_at DESC, id""",
                    (identity.organization_id,),
                )
                rows = cursor.fetchall()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"saved_searches": [
        {"saved_search_id": row[0], "name": row[1], "query": row[2], "filters": row[3],
         "created_at": row[4], "updated_at": row[5]}
        for row in rows
    ]}


@router.post("/saved-searches", status_code=201)
def create_saved_search(payload: SavedSearchCreate, request: Request) -> dict:
    _require_writer(request)
    identity = _identity(request)
    saved_search_id = uuid.uuid4().hex
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """INSERT INTO vc_saved_searches
                         (id, organization_id, name, query, filters, created_by)
                       VALUES (%s, %s, %s, %s, %s::jsonb, %s)
                       RETURNING id, name, query, filters, created_at, updated_at""",
                    (saved_search_id, identity.organization_id, payload.name,
                     payload.query, json.dumps(payload.filters), identity.user_id),
                )
                row = cursor.fetchone()
                cursor.execute(
                    """INSERT INTO vc_audit_events
                         (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'created saved search', %s::jsonb)""",
                    (uuid.uuid4().hex, identity.organization_id, identity.user_id,
                     json.dumps({"saved_search_id": saved_search_id})),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"saved_search_id": row[0], "name": row[1], "query": row[2],
            "filters": row[3], "created_at": row[4], "updated_at": row[5]}


@router.delete("/saved-searches/{saved_search_id}", status_code=204)
def delete_saved_search(saved_search_id: str, request: Request) -> Response:
    _require_writer(request)
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """DELETE FROM vc_saved_searches
                       WHERE organization_id = %s AND id = %s
                         AND (created_by = %s OR %s = 'admin')
                       RETURNING id""",
                    (identity.organization_id, saved_search_id, identity.user_id, _role(request)),
                )
                if not cursor.fetchone():
                    raise HTTPException(status_code=404, detail="Saved search not found")
                cursor.execute(
                    """INSERT INTO vc_audit_events
                         (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'deleted saved search', %s::jsonb)""",
                    (uuid.uuid4().hex, identity.organization_id, identity.user_id,
                     json.dumps({"saved_search_id": saved_search_id})),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(status_code=204)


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


@router.get("/watchlists")
def list_watchlist(request: Request) -> dict:
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT watch.id, watch.company_id, company.name, company.sector,
                              watch.refresh_interval_seconds, watch.next_refresh_at,
                              watch.last_success_at, watch.last_error, watch.created_at,
                              observation.status, observation.observed_at,
                              observation.results, observation.error_code,
                              observation.change_summary, prior_success.observed_at,
                              prior_success.results
                       FROM vc_watchlists AS watch
                       JOIN vc_companies AS company
                         ON company.organization_id = watch.organization_id
                        AND company.id = watch.company_id
                       LEFT JOIN LATERAL (
                         SELECT status, observed_at, results, error_code, change_summary
                         FROM vc_watchlist_observations
                         WHERE organization_id = watch.organization_id AND watchlist_id = watch.id
                         ORDER BY observed_at DESC LIMIT 1
                       ) AS observation ON true
                       LEFT JOIN LATERAL (
                         SELECT observed_at, results
                         FROM vc_watchlist_observations
                         WHERE organization_id = watch.organization_id AND watchlist_id = watch.id
                           AND status IN ('available', 'empty')
                         ORDER BY observed_at DESC LIMIT 1
                       ) AS prior_success ON true
                       WHERE watch.organization_id = %s
                       ORDER BY watch.next_refresh_at NULLS LAST, watch.created_at DESC""",
                    (identity.organization_id,),
                )
                rows = cursor.fetchall()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"watchlists": [
        {"watchlist_id": row[0], "company_id": row[1], "company_name": row[2],
         "sector": row[3], "refresh_interval_seconds": row[4], "next_refresh_at": row[5],
         "last_success_at": row[6], "last_error": row[7], "created_at": row[8],
         "latest_status": row[9], "latest_observed_at": row[10],
         "latest_results": row[11] if row[11] is not None else [],
         "latest_error_code": row[12],
         "latest_change": row[13] if row[13] is not None else {},
         "last_success_observed_at": row[14],
         "last_success_results": row[15] if row[15] is not None else []}
        for row in rows
    ]}


@router.post("/watchlists", status_code=201)
def add_watchlist_company(payload: WatchlistCreate, request: Request) -> dict:
    _require_writer(request)
    identity = _identity(request)
    watchlist_id = uuid.uuid4().hex
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM vc_companies WHERE organization_id = %s AND id = %s",
                    (identity.organization_id, payload.company_id),
                )
                if not cursor.fetchone():
                    raise HTTPException(status_code=404, detail="Company not found")
                cursor.execute(
                    """INSERT INTO vc_watchlists
                         (id, organization_id, company_id, added_by, next_refresh_at)
                       VALUES (%s, %s, %s, %s, now())
                       ON CONFLICT (organization_id, company_id) DO NOTHING
                       RETURNING id, company_id, next_refresh_at""",
                    (watchlist_id, identity.organization_id, payload.company_id, identity.user_id),
                )
                row = cursor.fetchone()
                created = row is not None
                if not row:
                    cursor.execute(
                        """SELECT id, company_id, next_refresh_at FROM vc_watchlists
                           WHERE organization_id = %s AND company_id = %s""",
                        (identity.organization_id, payload.company_id),
                    )
                    row = cursor.fetchone()
                if created:
                    cursor.execute(
                        """INSERT INTO vc_audit_events
                             (id, organization_id, actor_user_id, action, metadata)
                           VALUES (%s, %s, %s, 'added company to watchlist', %s::jsonb)""",
                        (uuid.uuid4().hex, identity.organization_id, identity.user_id,
                         json.dumps({"company_id": payload.company_id})),
                    )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"watchlist_id": row[0], "company_id": row[1], "next_refresh_at": row[2],
            "refresh_scheduling": "enabled", "created": created}


@router.delete("/watchlists/{watchlist_id}", status_code=204)
def remove_watchlist_company(watchlist_id: str, request: Request) -> Response:
    _require_writer(request)
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM vc_watchlists WHERE organization_id = %s AND id = %s RETURNING company_id",
                    (identity.organization_id, watchlist_id),
                )
                row = cursor.fetchone()
                if not row:
                    raise HTTPException(status_code=404, detail="Watchlist entry not found")
                cursor.execute(
                    """INSERT INTO vc_audit_events
                         (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'removed company from watchlist', %s::jsonb)""",
                    (uuid.uuid4().hex, identity.organization_id, identity.user_id,
                     json.dumps({"company_id": row[0]})),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(status_code=204)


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


def _excerpt_contains_numeric_value(value: Decimal, excerpt: str) -> bool:
    for token in re.findall(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?(?![\w.])", excerpt):
        try:
            if Decimal(token.replace(",", "")) == value:
                return True
        except Exception:
            continue
    return False


@router.get("/companies/{company_id}/tracked-metrics")
def list_company_tracked_metrics(company_id: str, request: Request) -> dict:
    """Return tenant-scoped metric definitions, history, and evidence provenance."""
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM vc_companies WHERE organization_id=%s AND id=%s",
                    (identity.organization_id, company_id),
                )
                if not cursor.fetchone():
                    raise HTTPException(status_code=404, detail="Company not found")
                cursor.execute(
                    """SELECT metric.id, metric.name, metric.unit, metric.threshold_direction,
                              metric.threshold_value, metric.active, metric.version,
                              metric.created_by, metric.created_at, metric.updated_at,
                              observation.id, observation.value, observation.observed_on,
                              observation.evidence_id, observation.supporting_excerpt,
                              observation.submitted_by, submitter.display_name,
                              observation.review_status, observation.reviewed_by,
                              reviewer.display_name, observation.reviewed_at,
                              observation.review_note, observation.threshold_crossed,
                              observation.previous_value, evidence.source_name, evidence.source_url,
                              evidence.provenance
                       FROM vc_tracked_metrics AS metric
                       LEFT JOIN LATERAL (
                         SELECT * FROM vc_metric_observations AS item
                         WHERE item.organization_id=metric.organization_id AND item.metric_id=metric.id
                         ORDER BY item.observed_on DESC, item.created_at DESC LIMIT 50
                       ) AS observation ON true
                       LEFT JOIN vc_evidence AS evidence
                         ON evidence.organization_id=observation.organization_id
                        AND evidence.id=observation.evidence_id
                       LEFT JOIN vc_users AS submitter ON submitter.id=observation.submitted_by
                       LEFT JOIN vc_users AS reviewer ON reviewer.id=observation.reviewed_by
                       WHERE metric.organization_id=%s AND metric.company_id=%s
                       ORDER BY metric.created_at, metric.id,
                                observation.observed_on DESC NULLS LAST, observation.created_at DESC NULLS LAST""",
                    (identity.organization_id, company_id),
                )
                rows = cursor.fetchall()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    metrics_by_id: dict[str, dict] = {}
    for row in rows:
        metric = metrics_by_id.setdefault(row[0], {
            "metric_id": row[0], "name": row[1], "unit": row[2],
            "threshold_direction": row[3], "threshold_value": row[4],
            "active": row[5], "version": row[6], "created_by": row[7],
            "created_at": row[8], "updated_at": row[9], "observations": [],
        })
        if row[10] is not None:
            metric["observations"].append({
                "observation_id": row[10], "value": row[11], "observed_on": row[12],
                "evidence_id": row[13], "supporting_excerpt": row[14],
                "submitted_by": row[15], "submitter_name": row[16] or "Workspace member",
                "review_status": row[17], "reviewed_by": row[18],
                "reviewer_name": row[19] or ("" if row[18] is None else "Workspace member"),
                "reviewed_at": row[20], "review_note": row[21] or "",
                "threshold_crossed": row[22], "previous_value": row[23],
                "source_name": row[24] or "Evidence", "source_url": safe_public_http_url(row[25]),
                "provenance": row[26],
            })
    return {"tracked_metrics": list(metrics_by_id.values())}


@router.post("/companies/{company_id}/tracked-metrics", status_code=201)
def create_company_tracked_metric(
    company_id: str, payload: TrackedMetricCreate, request: Request,
) -> dict:
    _require_writer(request)
    identity = _identity(request)
    metric_id = uuid.uuid4().hex
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM vc_companies WHERE organization_id=%s AND id=%s",
                    (identity.organization_id, company_id),
                )
                if not cursor.fetchone():
                    raise HTTPException(status_code=404, detail="Company not found")
                cursor.execute(
                    """INSERT INTO vc_tracked_metrics
                         (id, organization_id, company_id, name, unit, threshold_direction,
                          threshold_value, created_by)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT DO NOTHING
                       RETURNING id, name, unit, threshold_direction, threshold_value, version, created_at""",
                    (metric_id, identity.organization_id, company_id, payload.name,
                     payload.unit, payload.threshold_direction, payload.threshold_value, identity.user_id),
                )
                row = cursor.fetchone()
                if not row:
                    raise HTTPException(status_code=409, detail="A metric with this name and unit already exists")
                cursor.execute(
                    """INSERT INTO vc_audit_events(id,organization_id,actor_user_id,action,metadata)
                       VALUES (%s,%s,%s,'created tracked company metric',%s::jsonb)""",
                    (uuid.uuid4().hex, identity.organization_id, identity.user_id,
                     json.dumps({"company_id": company_id, "metric_id": metric_id,
                                 "threshold_direction": payload.threshold_direction})),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"metric": {"metric_id": row[0], "name": row[1], "unit": row[2],
                        "threshold_direction": row[3], "threshold_value": row[4],
                        "version": row[5], "created_at": row[6], "observations": []}}


@router.post("/tracked-metrics/{metric_id}/observations", status_code=201)
def submit_metric_observation(
    metric_id: str,
    payload: MetricObservationCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    _require_writer(request)
    if not idempotency_key or not re.fullmatch(r"[A-Za-z0-9._:-]{8,200}", idempotency_key):
        raise HTTPException(status_code=400, detail="A valid Idempotency-Key header is required")
    identity = _identity(request)
    fingerprint = hashlib.sha256(json.dumps({
        "metric_id": metric_id, "value": str(payload.value), "observed_on": payload.observed_on.isoformat(),
        "evidence_id": payload.evidence_id, "supporting_excerpt": payload.supporting_excerpt,
    }, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    observation_id = uuid.uuid4().hex
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                               (f"{identity.organization_id}:metric-observation:{idempotency_key}",))
                cursor.execute(
                    """SELECT id, request_fingerprint, review_status FROM vc_metric_observations
                       WHERE organization_id=%s AND idempotency_key=%s""",
                    (identity.organization_id, idempotency_key),
                )
                existing = cursor.fetchone()
                if existing:
                    if existing[1] != fingerprint:
                        raise HTTPException(status_code=409, detail="This Idempotency-Key was used for another observation")
                    return {"observation_id": existing[0], "review_status": existing[2], "replayed": True}
                cursor.execute(
                    """SELECT metric.company_id, metric.unit, metric.active
                       FROM vc_tracked_metrics AS metric
                       WHERE metric.organization_id=%s AND metric.id=%s FOR UPDATE""",
                    (identity.organization_id, metric_id),
                )
                metric = cursor.fetchone()
                if not metric:
                    raise HTTPException(status_code=404, detail="Tracked metric not found")
                if not metric[2]:
                    raise HTTPException(status_code=409, detail="This tracked metric is inactive")
                cursor.execute(
                    """SELECT evidence.excerpt, evidence.provenance
                       FROM vc_evidence AS evidence
                       JOIN vc_evaluations AS evaluation
                         ON evaluation.organization_id=evidence.organization_id
                        AND evaluation.id=evidence.evaluation_id
                       WHERE evidence.organization_id=%s AND evidence.id=%s
                         AND evaluation.company_id=%s""",
                    (identity.organization_id, payload.evidence_id, metric[0]),
                )
                evidence = cursor.fetchone()
                if not evidence:
                    raise HTTPException(status_code=404, detail="Evidence not found for this company")
                if payload.supporting_excerpt not in evidence[0]:
                    raise HTTPException(status_code=422, detail="Excerpt must match the selected evidence exactly")
                if not _excerpt_contains_numeric_value(payload.value, payload.supporting_excerpt):
                    raise HTTPException(status_code=422, detail="The cited excerpt must contain the recorded metric value")
                cursor.execute(
                    """INSERT INTO vc_metric_observations
                         (id,organization_id,metric_id,company_id,value,observed_on,evidence_id,
                          supporting_excerpt,submitted_by,idempotency_key,request_fingerprint)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                       RETURNING id, review_status, created_at""",
                    (observation_id, identity.organization_id, metric_id, metric[0], payload.value,
                     payload.observed_on, payload.evidence_id, payload.supporting_excerpt,
                     identity.user_id, idempotency_key, fingerprint),
                )
                row = cursor.fetchone()
                cursor.execute(
                    """INSERT INTO vc_audit_events(id,organization_id,actor_user_id,action,metadata)
                       VALUES (%s,%s,%s,'submitted tracked metric observation',%s::jsonb)""",
                    (uuid.uuid4().hex, identity.organization_id, identity.user_id,
                     json.dumps({"company_id": metric[0], "metric_id": metric_id,
                                 "observation_id": observation_id, "evidence_id": payload.evidence_id,
                                 "evidence_provenance": evidence[1]})),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"observation_id": row[0], "review_status": row[1], "created_at": row[2], "replayed": False}


@router.post("/tracked-metrics/{metric_id}/observations/{observation_id}/review")
def review_metric_observation(
    metric_id: str, observation_id: str, payload: MetricObservationReview, request: Request,
) -> dict:
    _require_writer(request)
    identity = _identity(request)
    crossed = False
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT metric.company_id, metric.name, metric.unit,
                              metric.threshold_direction, metric.threshold_value, metric.active
                       FROM vc_tracked_metrics AS metric
                       WHERE metric.organization_id=%s AND metric.id=%s FOR UPDATE""",
                    (identity.organization_id, metric_id),
                )
                metric = cursor.fetchone()
                if not metric:
                    raise HTTPException(status_code=404, detail="Tracked metric not found")
                cursor.execute(
                    """SELECT observation.value, observation.observed_on,
                              observation.review_status, observation.submitted_by,
                              observation.evidence_id
                       FROM vc_metric_observations AS observation
                       WHERE observation.organization_id=%s AND observation.metric_id=%s
                         AND observation.id=%s FOR UPDATE""",
                    (identity.organization_id, metric_id, observation_id),
                )
                observation = cursor.fetchone()
                if not observation:
                    raise HTTPException(status_code=404, detail="Metric observation not found")
                if observation[2] != "pending":
                    if observation[2] == payload.status:
                        return {"observation_id": observation_id, "review_status": observation[2], "replayed": True}
                    raise HTTPException(status_code=409, detail="This observation was already reviewed")
                previous = None
                if payload.status == "accepted":
                    cursor.execute(
                        """SELECT value, observed_on FROM vc_metric_observations
                           WHERE organization_id=%s AND metric_id=%s AND review_status='accepted'
                           ORDER BY observed_on DESC, created_at DESC LIMIT 1""",
                        (identity.organization_id, metric_id),
                    )
                    previous = cursor.fetchone()
                    if previous and observation[1] <= previous[1]:
                        raise HTTPException(status_code=409, detail="Record observations in date order; this date is not newer than the accepted value")
                    if metric[5] and previous:
                        old_value, new_value, threshold = previous[0], observation[0], metric[4]
                        crossed = (
                            metric[3] == "above" and old_value < threshold <= new_value
                        ) or (
                            metric[3] == "below" and old_value > threshold >= new_value
                        )
                cursor.execute(
                    """UPDATE vc_metric_observations
                       SET review_status=%s, reviewed_by=%s, reviewed_at=now(), review_note=%s,
                           threshold_crossed=%s, previous_value=%s
                       WHERE organization_id=%s AND metric_id=%s AND id=%s
                       RETURNING reviewed_at""",
                    (payload.status, identity.user_id, payload.note.strip() or None,
                     crossed, previous[0] if crossed and previous else None,
                     identity.organization_id, metric_id, observation_id),
                )
                reviewed_at = cursor.fetchone()[0]
                cursor.execute(
                    """INSERT INTO vc_audit_events(id,organization_id,actor_user_id,action,metadata)
                       VALUES (%s,%s,%s,'reviewed tracked metric observation',%s::jsonb)""",
                    (uuid.uuid4().hex, identity.organization_id, identity.user_id,
                     json.dumps({"company_id": metric[0], "metric_id": metric_id,
                                 "observation_id": observation_id, "status": payload.status,
                                 "threshold_crossed": crossed})),
                )
                if crossed:
                    cursor.execute("SELECT name FROM vc_companies WHERE organization_id=%s AND id=%s",
                                   (identity.organization_id, metric[0]))
                    company = cursor.fetchone()
                    base_url = os.getenv("VC_BRAIN_WEB_BASE_URL", "http://localhost:3000").strip().rstrip("/")
                    deep_link = (f"{base_url}/?organizationId={quote(identity.organization_id, safe='')}"
                                 f"&company={quote(metric[0], safe='')}")
                    safe_company = str(company[0]).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                    safe_metric = str(metric[1]).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                    old_value = str(previous[0])
                    new_value = str(observation[0])
                    payload_json = {
                        "text": (f"VC Brain: reviewed metric threshold crossed for {safe_company}: {safe_metric} "
                                 f"{old_value} → {new_value} {metric[2]}. "
                                 f"<{deep_link}|Review evidence and history>. This is a threshold alert, not a verified momentum conclusion."),
                        "unfurl_links": False, "unfurl_media": False,
                    }
                    cursor.execute(
                        """INSERT INTO vc_notification_outbox
                             (id,organization_id,provider,event_type,event_key,payload,status,available_at)
                           SELECT %s,%s,'slack','tracked_metric.threshold_crossed',%s,%s::jsonb,'queued',now()
                           WHERE EXISTS (SELECT 1 FROM vc_slack_integrations WHERE organization_id=%s)
                           ON CONFLICT (organization_id,event_key) WHERE event_key IS NOT NULL DO NOTHING""",
                        (uuid.uuid4().hex, identity.organization_id,
                         f"metric-threshold:{metric_id}:{observation_id}",
                         json.dumps(payload_json), identity.organization_id),
                    )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"observation_id": observation_id, "review_status": payload.status,
            "reviewed_at": reviewed_at, "threshold_crossed": crossed, "replayed": False}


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

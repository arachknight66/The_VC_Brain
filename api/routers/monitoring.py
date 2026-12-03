"""/api/v1 monitoring routes."""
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

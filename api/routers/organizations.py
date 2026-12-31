"""/api/v1 organizations routes."""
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
    OrganizationCreate,
    OrganizationDeletionConfirmation,
    OrganizationThesisUpdate,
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


@router.post("/organizations", status_code=201)
def create_organization(payload: OrganizationCreate, request: Request) -> dict:
    """Allow an authenticated user to create a self-serve organization workspace."""
    identity = _identity(request)
    org_id = f"org_{uuid.uuid4().hex[:16]}"
    max_orgs = int(os.getenv("VC_BRAIN_MAX_ORGS_PER_USER", "5") or "5")
    display_name = payload.display_name or identity.email.split("@", 1)[0]
    try:
        with tenant_connection("organization-context", identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT id, name, fund_type, thesis_summary, deleted_at, purge_after, deletion_status
                       FROM vc_create_self_serve_organization(%s, %s, %s, %s, %s, %s, %s, %s)""",
                    (
                        org_id,
                        payload.name,
                        payload.fund_type,
                        payload.thesis_summary,
                        identity.user_id,
                        identity.email,
                        display_name,
                        max_orgs,
                    ),
                )
                row = cursor.fetchone()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail="Organization service unavailable") from exc
    except Exception as exc:  # noqa: BLE001
        if "organization_limit_reached" in str(exc):
            raise HTTPException(
                status_code=403,
                detail=f"You have reached the limit of {max_orgs} active workspaces on your account.",
            ) from exc
        raise

    created = {
        "id": row[0],
        "name": row[1],
        "fund_type": row[2],
        "thesis_summary": row[3],
        "deleted_at": row[4].isoformat() if row[4] else None,
        "purge_after": row[5].isoformat() if row[5] else None,
        "deletion_status": row[6],
    }
    try:
        organizations = list_user_organizations(identity)
    except DatabaseUnavailable:
        organizations = [{**created, "role": "admin"}]
    public_organizations = [
        {key: item[key] for key in ("id", "name", "deleted_at", "purge_after", "deletion_status")}
        for item in organizations
    ]
    return {
        "organization": {key: created[key] for key in ("id", "name", "deleted_at", "purge_after", "deletion_status")},
        "organizations": public_organizations,
        "role": "admin",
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
                              purge_job.attempt_count, purge_job.failure_code, purge_job.failure_detail,
                              organization.thesis_summary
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
    return {"organization_id": identity.organization_id, "name": row[0], "thesis_summary": row[12] or "", "deleted_at": row[1],
            "purge_after": row[2], "deletion_status": row[3], "role": row[4], "purge_job": purge_job}

@router.patch("/organization")
def update_organization_thesis(payload: OrganizationThesisUpdate, request: Request) -> dict:
    """Change the thesis that new evaluations are screened against."""
    _require_admin(request)
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """UPDATE vc_organizations SET thesis_summary = %s
                       WHERE id = %s AND deleted_at IS NULL
                       RETURNING thesis_summary""",
                    (payload.thesis_summary, identity.organization_id),
                )
                row = cursor.fetchone()
                if row is None:
                    raise HTTPException(status_code=404, detail="Organization not found")
                cursor.execute(
                    """INSERT INTO vc_audit_events
                         (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'updated investment thesis', %s::jsonb)""",
                    (uuid.uuid4().hex, identity.organization_id, identity.user_id,
                     json.dumps({"thesis_summary": row[0]})),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"organization_id": identity.organization_id, "thesis_summary": row[0]}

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

def _require_free_seat(
    cursor, organization_id: str, *, user_id: str | None = None, invited_email: str | None = None,
) -> None:
    """Refuse a new member or invitation once the plan's seats are taken."""
    try:
        cursor.execute("SELECT vc_require_free_seat(%s, %s, %s)", (organization_id, user_id, invited_email))
    except Exception as exc:
        if getattr(exc, "sqlstate", None) != "VCS01":
            raise
        detail = (
            f"{exc.diag.message_primary} Remove a member or an open invitation, or ask for a larger plan."
            if invited_email
            else "This workspace has no free seat left. Ask its administrator to make room, then open the link again."
        )
        raise HTTPException(status_code=409, detail=detail) from exc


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
                _require_free_seat(cursor, identity.organization_id, invited_email=payload.email)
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
                _require_free_seat(cursor, identity.organization_id, user_id=identity.user_id)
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

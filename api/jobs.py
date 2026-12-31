"""PostgreSQL-backed intake and lease/checkpoint primitives."""
from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from typing import Any

from api.database import tenant_connection
from utils.safe_urls import safe_public_http_url

CLAIMABLE_WORKER_JOB_TYPES = (
    "evaluation", "watchlist_refresh", "sourcing_preview", "semantic_index", "organization_export",
    "organization_deletion_purge",
)


class DuplicateCompanyError(ValueError):
    def __init__(self, candidates: list[dict[str, Any]], *, code: str = "duplicate_company"):
        super().__init__("A company with this name already exists in this organization")
        self.candidates = candidates
        self.code = code


class SignalNotPromotableError(ValueError):
    """The signal is unavailable or has not been accepted by a human reviewer."""


class SignalAlreadyPromotedError(ValueError):
    def __init__(self, company_id: str, evaluation_id: str):
        super().__init__("This signal was already promoted to diligence")
        self.company_id = company_id
        self.evaluation_id = evaluation_id


class JobNotFoundError(LookupError):
    pass


class StaleLeaseError(RuntimeError):
    pass


class IdempotencyConflictError(ValueError):
    pass


class RateLimitExceeded(RuntimeError):
    code = "intake_rate_limited"

    def __init__(self, retry_after_seconds: int = 3600):
        super().__init__("Request limit reached for this user")
        self.retry_after_seconds = retry_after_seconds


class MonthlyLimitReached(RateLimitExceeded):
    """The workspace's monthly evaluations are used up. The database words the message."""

    code = "monthly_evaluation_limit"

    def __init__(self, message: str):
        now = datetime.now(timezone.utc)
        next_month = (now.replace(day=1) + timedelta(days=32)).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        super().__init__(max(1, int((next_month - now).total_seconds())))
        self.args = (message,)


class ArtifactStorageUnavailable(RuntimeError):
    pass


class ArtifactStorageQuotaExceeded(RuntimeError):
    pass


class ArtifactStorageIdempotencyConflict(RuntimeError):
    pass


class OrganizationExportAdminRevoked(RuntimeError):
    pass


@dataclass(frozen=True)
class JobLease:
    job_id: str
    organization_id: str
    job_type: str
    payload: dict[str, Any]
    worker_id: str
    fencing_token: int
    attempt_count: int
    created_by: str | None = None


def _normalized_name(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().casefold())


def _company_identity_lock_key(organization_id: str, normalized_name: str) -> str:
    """Serialize canonical-name creation and confirmed aliases in one namespace."""
    return f"{organization_id}:company:{normalized_name}"


def _primary_name_token(value: str) -> str:
    """Drop only leading articles; the first substantive token is the brand cue."""
    tokens = _normalized_name(value).split()
    while tokens and tokens[0] in {"the", "a", "an"}:
        tokens.pop(0)
    return tokens[0] if tokens else ""


class PostgresJobRepository:
    def enqueue_semantic_index(
        self,
        *,
        organization_id: str,
        user_id: str,
        idempotency_key: str,
        entity_type: str,
        entity_id: str,
        company_id: str,
    ) -> dict[str, Any]:
        """Queue an explicit, tenant-scoped company/evaluation summary embedding."""
        if entity_type not in {"company", "evaluation"}:
            raise ValueError("Unsupported semantic index entity type")
        if not isinstance(entity_id, str) or not entity_id or len(entity_id) > 200:
            raise ValueError("Semantic index entity identifier is invalid")
        if not isinstance(company_id, str) or not company_id or len(company_id) > 200:
            raise ValueError("Semantic index company identifier is invalid")
        if entity_type == "company" and entity_id != company_id:
            raise ValueError("Company index identifier must match company identifier")
        if not re.fullmatch(r"[A-Za-z0-9._:-]{8,200}", idempotency_key or ""):
            raise ValueError("A valid Idempotency-Key is required")
        request_data = {
            "entity_type": entity_type, "entity_id": entity_id, "company_id": company_id,
        }
        fingerprint = hashlib.sha256(
            json.dumps(request_data, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        payload = {**request_data, "request_fingerprint": fingerprint}

        with tenant_connection(organization_id, user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (f"{organization_id}:{idempotency_key}",),
                )
                cursor.execute(
                    """SELECT id, job_type, payload, created_by FROM vc_jobs
                       WHERE organization_id=%s AND idempotency_key=%s LIMIT 1""",
                    (organization_id, idempotency_key),
                )
                existing = cursor.fetchone()
                if existing:
                    old_payload = existing[2] if isinstance(existing[2], dict) else json.loads(existing[2])
                    if (
                        existing[1] != "semantic_index" or existing[3] != user_id
                        or old_payload.get("request_fingerprint") != fingerprint
                    ):
                        raise IdempotencyConflictError(
                            "This Idempotency-Key was already used with a different request"
                        )
                    return {"job_id": existing[0], "replayed": True}

                cursor.execute(
                    "SELECT id FROM vc_companies WHERE organization_id=%s AND id=%s",
                    (organization_id, company_id),
                )
                if not cursor.fetchone():
                    raise JobNotFoundError("Company not found")
                if entity_type == "evaluation":
                    cursor.execute(
                        """SELECT id FROM vc_evaluations
                           WHERE organization_id=%s AND company_id=%s AND id=%s
                             AND status='succeeded' AND result_json IS NOT NULL""",
                        (organization_id, company_id, entity_id),
                    )
                    if not cursor.fetchone():
                        raise JobNotFoundError("Completed evaluation not found for this company")

                cursor.execute(
                    """SELECT count(*) FROM vc_jobs
                       WHERE organization_id=%s AND created_by=%s AND job_type='semantic_index'
                         AND created_at >= now()-interval '1 hour'""",
                    (organization_id, user_id),
                )
                if int(cursor.fetchone()[0]) >= 20:
                    raise RateLimitExceeded()
                cursor.execute(
                    """SELECT count(*) FROM vc_jobs WHERE organization_id=%s
                       AND job_type='semantic_index' AND status IN ('queued','running')""",
                    (organization_id,),
                )
                if int(cursor.fetchone()[0]) >= 10:
                    raise RateLimitExceeded(300)

                job_id = str(uuid.uuid4())
                cursor.execute(
                    """INSERT INTO vc_jobs
                         (id,organization_id,job_type,idempotency_key,status,payload,created_by)
                       VALUES (%s,%s,'semantic_index',%s,'queued',%s::jsonb,%s)""",
                    (job_id, organization_id, idempotency_key, json.dumps(payload), user_id),
                )
                cursor.execute(
                    """INSERT INTO vc_job_stages(id,organization_id,job_id,stage_key,status)
                       VALUES (%s,%s,%s,'embedding','queued')""",
                    (str(uuid.uuid4()), organization_id, job_id),
                )
                cursor.execute(
                    """INSERT INTO vc_job_events(organization_id,job_id,event_type,payload)
                       VALUES (%s,%s,'queued',%s::jsonb)""",
                    (organization_id, job_id, json.dumps({"stage": "embedding", "entity_type": entity_type})),
                )
                cursor.execute(
                    """INSERT INTO vc_audit_events(id,organization_id,actor_user_id,action,metadata)
                       VALUES (%s,%s,%s,'queued semantic index',%s::jsonb)""",
                    (str(uuid.uuid4()), organization_id, user_id,
                     json.dumps({"job_id": job_id, **request_data})),
                )
                return {"job_id": job_id, "replayed": False}

    def enqueue_organization_export(self, *, organization_id: str, user_id: str, idempotency_key: str) -> dict[str, Any]:
        """Queue a durable, administrator-requested tenant snapshot export."""
        fingerprint = hashlib.sha256(b"vc-brain-organization-export-v1").hexdigest()
        with tenant_connection(organization_id, user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"{organization_id}:{idempotency_key}",))
                cursor.execute(
                    "SELECT id, job_type, payload FROM vc_jobs WHERE organization_id=%s AND idempotency_key=%s LIMIT 1",
                    (organization_id, idempotency_key),
                )
                existing = cursor.fetchone()
                if existing:
                    existing_payload = existing[2] if isinstance(existing[2], dict) else json.loads(existing[2])
                    if existing[1] != "organization_export" or existing_payload.get("request_fingerprint") != fingerprint:
                        raise IdempotencyConflictError("This Idempotency-Key was already used with a different request")
                    return {"job_id": existing[0], "replayed": True}
                active_limit = 2
                cursor.execute(
                    "SELECT count(*) FROM vc_jobs WHERE organization_id=%s AND job_type='organization_export' AND status IN ('queued','running')",
                    (organization_id,),
                )
                if int(cursor.fetchone()[0]) >= active_limit:
                    raise RateLimitExceeded(300)

                job_id = str(uuid.uuid4())
                export_id = str(uuid.uuid4())
                payload = {
                    "schema_version": "vc-brain-organization-export-v1",
                    "request_fingerprint": fingerprint,
                    "export_id": export_id,
                }
                cursor.execute(
                    """INSERT INTO vc_jobs (id, organization_id, job_type, idempotency_key, status, payload, created_by)
                       VALUES (%s,%s,'organization_export',%s,'queued',%s::jsonb,%s)""",
                    (job_id, organization_id, idempotency_key, json.dumps(payload), user_id),
                )
                cursor.execute(
                    "INSERT INTO vc_organization_exports (id, organization_id, job_id, created_by) VALUES (%s,%s,%s,%s)",
                    (export_id, organization_id, job_id, user_id),
                )
                for stage in ("snapshot", "bundle", "upload"):
                    cursor.execute(
                        "INSERT INTO vc_job_stages (id, organization_id, job_id, stage_key, status) VALUES (%s,%s,%s,%s,'queued')",
                        (str(uuid.uuid4()), organization_id, job_id, stage),
                    )
                cursor.execute(
                    "INSERT INTO vc_job_events (organization_id, job_id, event_type, payload) VALUES (%s,%s,'queued',%s::jsonb)",
                    (organization_id, job_id, json.dumps({"stage": "snapshot"})),
                )
                cursor.execute(
                    "INSERT INTO vc_audit_events (id,organization_id,actor_user_id,action,metadata) VALUES (%s,%s,%s,'requested organization export',%s::jsonb)",
                    (str(uuid.uuid4()), organization_id, user_id, json.dumps({"job_id": job_id, "export_id": export_id})),
                )
                return {"job_id": job_id, "replayed": False}

    def reserve_artifact_storage(self, *, organization_id: str, user_id: str, idempotency_key: str, fingerprint: str, byte_size: int) -> str:
        """Atomically reserve bytes under platform and organization storage caps."""
        try:
            platform_limit = int(os.getenv("VC_BRAIN_STORAGE_MAX_BYTES", "0"))
        except ValueError:
            platform_limit = 0
        if not 1 <= byte_size <= 100 * 1024 * 1024:
            raise ValueError("Stored object size is outside the supported range")
        with tenant_connection(organization_id, user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT vc_reserve_artifact_storage(%s,%s,%s,%s,%s,%s)",
                    (organization_id, idempotency_key, fingerprint, byte_size, platform_limit, user_id),
                )
                status = cursor.fetchone()[0]
                if status == "storage_disabled":
                    if platform_limit <= 0:
                        raise ArtifactStorageUnavailable("Platform artifact storage is not enabled; ask the operator to configure the storage cap")
                    raise ArtifactStorageQuotaExceeded("Organization storage is disabled; ask an admin to configure a storage cap")
                if status == "quota_exceeded":
                    raise ArtifactStorageQuotaExceeded("Storage limit reached; ask an admin to increase the cap or free space")
                if status == "key_conflict":
                    raise ArtifactStorageIdempotencyConflict("This Idempotency-Key was already used with a different artifact")
                return status

    def cancel_artifact_storage_reservation(self, *, organization_id: str, user_id: str, idempotency_key: str) -> None:
        with tenant_connection(organization_id, user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute("UPDATE vc_storage_reservations SET status='cancelled' WHERE organization_id=%s AND idempotency_key=%s AND status='reserved'", (organization_id, idempotency_key))

    def complete_organization_export(
        self, lease: JobLease, *, export_id: str, object_key: str, byte_size: int,
        sha256: str, reservation_key: str, expires_days: int = 7,
    ) -> None:
        """Publish an export artifact only while the current worker lease is valid."""
        with tenant_connection(lease.organization_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT 1 FROM vc_jobs WHERE organization_id=%s AND id=%s AND job_type='organization_export'
                         AND status='running' AND lease_owner=%s AND fencing_token=%s AND lease_expires_at > now()
                       FOR UPDATE""",
                    (lease.organization_id, lease.job_id, lease.worker_id, lease.fencing_token),
                )
                if not cursor.fetchone():
                    raise StaleLeaseError("Worker lease expired or was superseded")
                cursor.execute(
                    "SELECT 1 FROM vc_memberships WHERE organization_id=%s AND user_id=%s AND role='admin' AND revoked_at IS NULL",
                    (lease.organization_id, lease.created_by),
                )
                if not cursor.fetchone():
                    raise OrganizationExportAdminRevoked("The export requester is no longer an organization admin")
                cursor.execute(
                    """UPDATE vc_organization_exports SET object_key=%s, byte_size=%s, sha256=%s,
                              completed_at=now(), expires_at=now()+(%s * interval '1 day')
                       WHERE organization_id=%s AND job_id=%s AND id=%s""",
                    (object_key, byte_size, sha256, max(1, min(expires_days, 30)),
                     lease.organization_id, lease.job_id, export_id),
                )
                if cursor.rowcount != 1:
                    raise JobNotFoundError("Organization export record not found")
                cursor.execute(
                    """UPDATE vc_storage_reservations SET status='committed', organization_export_id=%s
                       WHERE organization_id=%s AND idempotency_key=%s AND status='reserved'""",
                    (export_id, lease.organization_id, reservation_key),
                )
                if cursor.rowcount != 1:
                    raise ArtifactStorageUnavailable("Export storage reservation could not be committed")

    def prepare_organization_export_attempt(self, lease: JobLease, *, storage) -> None:
        """Remove a prior incomplete bundle before a fenced retry rebuilds it."""
        with tenant_connection(lease.organization_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT export.id, export.object_key FROM vc_organization_exports AS export
                       JOIN vc_jobs AS job ON job.organization_id=export.organization_id AND job.id=export.job_id
                       WHERE export.organization_id=%s AND export.job_id=%s AND job.status='running'
                         AND job.lease_owner=%s AND job.fencing_token=%s AND job.lease_expires_at > now()
                       FOR UPDATE OF export, job""",
                    (lease.organization_id, lease.job_id, lease.worker_id, lease.fencing_token),
                )
                row = cursor.fetchone()
                if not row:
                    raise StaleLeaseError("Worker lease expired or was superseded")
                export_id, old_key = row
                previous_reservation_key = f"organization-export:{lease.job_id}:{lease.fencing_token - 1}"
                cursor.execute(
                    "SELECT object_key FROM vc_storage_reservations WHERE organization_id=%s AND idempotency_key=%s AND status='reserved' FOR UPDATE",
                    (lease.organization_id, previous_reservation_key),
                )
                reservation = cursor.fetchone()
                if reservation and reservation[0] and reservation[0] != old_key:
                    storage.delete_if_exists(reservation[0])
                cursor.execute(
                    "UPDATE vc_storage_reservations SET status='cancelled' WHERE organization_id=%s AND idempotency_key=%s AND status='reserved'",
                    (lease.organization_id, previous_reservation_key),
                )
                if old_key:
                    storage.delete_if_exists(old_key)
                    cursor.execute(
                        """UPDATE vc_organization_exports SET object_key=NULL, byte_size=NULL, sha256=NULL,
                                  completed_at=NULL, expires_at=NULL
                           WHERE organization_id=%s AND id=%s""",
                        (lease.organization_id, export_id),
                    )

    def get_organization_export(self, organization_id: str, user_id: str, job_id: str) -> dict[str, Any]:
        with tenant_connection(organization_id, user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT job.status, job.failure_code, job.failure_detail, export.id,
                              CASE WHEN export.expires_at > now() THEN export.object_key ELSE NULL END,
                              export.byte_size, export.sha256, export.expires_at
                       FROM vc_jobs AS job JOIN vc_organization_exports AS export
                         ON export.organization_id=job.organization_id AND export.job_id=job.id
                       WHERE job.organization_id=%s AND job.id=%s AND job.job_type='organization_export'""",
                    (organization_id, job_id),
                )
                row = cursor.fetchone()
        if not row:
            raise JobNotFoundError("Organization export not found")
        return {
            "job_id": job_id, "status": row[0],
            "failure": {"code": row[1], "detail": row[2]} if row[1] else None,
            "export_id": row[3], "object_key": row[4], "byte_size": row[5],
            "sha256": row[6], "expires_at": row[7],
        }

    def reap_expired_organization_exports(self, *, organization_id: str, user_id: str, storage, limit: int = 10) -> int:
        removed = 0
        with tenant_connection(organization_id, user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT id, object_key FROM vc_organization_exports
                       WHERE organization_id=%s AND expires_at <= now()
                       ORDER BY expires_at LIMIT %s FOR UPDATE SKIP LOCKED""",
                    (organization_id, max(1, min(limit, 50))),
                )
                expired = cursor.fetchall()
                for export_id, object_key in expired:
                    if object_key:
                        storage.delete_if_exists(object_key)
                    cursor.execute("DELETE FROM vc_organization_exports WHERE organization_id=%s AND id=%s", (organization_id, export_id))
                    removed += 1
        return removed

    def set_artifact_storage_object_key(self, *, organization_id: str, user_id: str, idempotency_key: str, object_key: str) -> None:
        """Persist the server-derived key before upload so crash recovery can remove an orphan."""
        with tenant_connection(organization_id, user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE vc_storage_reservations SET object_key=%s WHERE organization_id=%s AND idempotency_key=%s AND status='reserved'",
                    (object_key, organization_id, idempotency_key),
                )

    def reconcile_stale_artifact_storage_reservations(
        self, *, organization_id: str, user_id: str, storage,
        older_than_seconds: int = 86400, batch_size: int = 10,
    ) -> int:
        """Release old reservations only when no committed artifact or job can own them."""
        age = max(3600, min(int(older_than_seconds), 30 * 86400))
        limit = max(1, min(int(batch_size), 100))
        reconciled = 0
        with tenant_connection(organization_id, user_id) as connection:
            with connection.cursor() as cursor:
                # Serialize against the quota reservation function and retain row locks
                # until external deletion and cancellation commit together.
                cursor.execute("SELECT pg_advisory_xact_lock(742190331)")
                cursor.execute(
                    """SELECT r.idempotency_key, r.object_key
                       FROM vc_storage_reservations AS r
                       WHERE r.organization_id=%s AND r.status='reserved'
                         AND r.artifact_id IS NULL
                         AND r.created_at < now() - (%s * interval '1 second')
                         AND NOT EXISTS (
                           SELECT 1 FROM vc_jobs AS job
                           WHERE job.organization_id=r.organization_id
                             AND job.idempotency_key=r.idempotency_key
                         )
                       ORDER BY r.created_at
                       LIMIT %s FOR UPDATE OF r SKIP LOCKED""",
                    (organization_id, age, limit),
                )
                stale = cursor.fetchall()
                for idempotency_key, object_key in stale:
                    if object_key:
                        storage.delete_if_exists(object_key)
                    cursor.execute(
                        """UPDATE vc_storage_reservations SET status='cancelled'
                           WHERE organization_id=%s AND idempotency_key=%s AND status='reserved'""",
                        (organization_id, idempotency_key),
                    )
                    reconciled += 1
        return reconciled

    def assert_intake_capacity(self, *, organization_id: str, user_id: str, idempotency_key: str) -> None:
        """Avoid storing uploads for users already over the hourly intake limit."""
        try:
            intake_limit = int(os.getenv("VC_BRAIN_MAX_INTAKES_PER_USER_PER_HOUR", "20"))
        except ValueError:
            intake_limit = 20
        intake_limit = max(1, min(intake_limit, 200))
        with tenant_connection(organization_id, user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT 1 FROM vc_jobs WHERE organization_id=%s AND idempotency_key=%s LIMIT 1",
                    (organization_id, idempotency_key),
                )
                if cursor.fetchone():
                    return
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (f"{organization_id}:intake-rate:{user_id}",),
                )
                cursor.execute(
                    """SELECT COUNT(*) FROM vc_jobs
                       WHERE organization_id=%s AND created_by=%s
                         AND created_at >= now() - interval '1 hour'""",
                    (organization_id, user_id),
                )
                if cursor.fetchone()[0] >= intake_limit:
                    raise RateLimitExceeded()

    def create_evaluation(
        self,
        *,
        organization_id: str,
        user_id: str,
        idempotency_key: str,
        request: dict[str, Any],
    ) -> dict[str, Any]:
        """Create a company/evaluation/job atomically, or replay an idempotent submit."""
        request_fingerprint = hashlib.sha256(
            json.dumps(request, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        with tenant_connection(organization_id, user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (f"{organization_id}:{idempotency_key}",),
                )
                cursor.execute(
                    """SELECT id, payload FROM vc_jobs
                       WHERE organization_id = %s AND idempotency_key = %s LIMIT 1""",
                    (organization_id, idempotency_key),
                )
                existing = cursor.fetchone()
                if existing:
                    payload = existing[1]
                    if isinstance(payload, str):
                        payload = json.loads(payload)
                    if payload.get("request_fingerprint") != request_fingerprint:
                        raise IdempotencyConflictError(
                            "This Idempotency-Key was already used with a different request"
                        )
                    return {
                        "job_id": existing[0],
                        "company_id": payload["company_id"],
                        "evaluation_id": payload["evaluation_id"],
                        "replayed": True,
                    }

                artifact = request.get("artifact")
                if artifact:
                    cursor.execute("SELECT fingerprint,byte_size,status FROM vc_storage_reservations WHERE organization_id=%s AND idempotency_key=%s FOR UPDATE", (organization_id, idempotency_key))
                    reservation = cursor.fetchone()
                    if not reservation or reservation[0] != artifact.get("storage_fingerprint") or reservation[1] != artifact.get("byte_size") or reservation[2] != "reserved":
                        raise ValueError("Private artifact storage reservation is missing or no longer valid")

                try:
                    intake_limit = int(os.getenv("VC_BRAIN_MAX_INTAKES_PER_USER_PER_HOUR", "20"))
                except ValueError:
                    intake_limit = 20
                intake_limit = max(1, min(intake_limit, 200))
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (f"{organization_id}:intake-rate:{user_id}",),
                )
                cursor.execute(
                    """SELECT COUNT(*) FROM vc_jobs
                       WHERE organization_id = %s AND created_by = %s
                         AND created_at >= now() - interval '1 hour'""",
                    (organization_id, user_id),
                )
                if cursor.fetchone()[0] >= intake_limit:
                    raise RateLimitExceeded()

                signal_row = None
                source_signal_id = request.get("source_signal_id")
                if source_signal_id:
                    cursor.execute(
                        """SELECT id, source, title, source_url, summary, observed_at, status,
                                  promoted_company_id, promoted_evaluation_id
                           FROM vc_signals WHERE organization_id=%s AND id=%s FOR UPDATE""",
                        (organization_id, source_signal_id),
                    )
                    signal_row = cursor.fetchone()
                    if not signal_row or signal_row[6] != "accepted":
                        raise SignalNotPromotableError("Only an accepted sourcing signal can start diligence")
                    if signal_row[7] and signal_row[8]:
                        raise SignalAlreadyPromotedError(signal_row[7], signal_row[8])

                company_id = request.get("company_id")
                normalized = _normalized_name(request["company_name"])
                if request["intent"] == "new_company":
                    cursor.execute(
                        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                        (_company_identity_lock_key(organization_id, normalized),),
                    )
                    cursor.execute(
                        """SELECT id, name FROM vc_companies
                           WHERE organization_id = %s AND normalized_name = %s
                           ORDER BY created_at DESC LIMIT 5""",
                        (organization_id, normalized),
                    )
                    candidates = cursor.fetchall()
                    if candidates:
                        raise DuplicateCompanyError(
                            [
                                {"company_id": row[0], "name": row[1], "match_type": "exact_name", "similarity": 1.0}
                                for row in candidates
                            ]
                        )
                    cursor.execute(
                        """SELECT company.id, company.name
                           FROM vc_company_aliases AS alias
                           JOIN vc_companies AS company
                             ON company.organization_id=alias.organization_id AND company.id=alias.company_id
                           WHERE alias.organization_id=%s AND alias.normalized_alias=%s
                           LIMIT 5""",
                        (organization_id, normalized),
                    )
                    alias_matches = cursor.fetchall()
                    if alias_matches:
                        raise DuplicateCompanyError(
                            [
                                {"company_id": row[0], "name": row[1], "match_type": "confirmed_alias", "similarity": 1.0}
                                for row in alias_matches
                            ]
                        )
                    if not request.get("confirmed_distinct_company") and len(normalized) >= 5:
                        # pg_trgm's GIN index narrows the candidates. The result is
                        # only a prompt for a human decision; it never links records.
                        # Supabase installs this extension in its protected
                        # `extensions` schema; local PostgreSQL may put it in public.
                        cursor.execute("SET LOCAL search_path = public, extensions, pg_temp")
                        cursor.execute("SELECT set_config('pg_trgm.similarity_threshold', '0.42', true)")
                        cursor.execute(
                            """SELECT id, name, normalized_name, similarity(normalized_name, %s) AS score
                               FROM vc_companies
                               WHERE organization_id=%s AND normalized_name %% %s
                                 AND normalized_name <> %s
                                 AND similarity(normalized_name, %s) >= 0.42
                               ORDER BY score DESC, id
                               LIMIT 50""",
                            (normalized, organization_id, normalized, normalized, normalized),
                        )
                        similar = cursor.fetchall()
                        similar = [
                            row for row in similar
                            if SequenceMatcher(
                                None,
                                _primary_name_token(normalized),
                                _primary_name_token(row[2]),
                            ).ratio() >= 0.72
                        ][:5]
                        if similar:
                            raise DuplicateCompanyError(
                                [
                                    {
                                        "company_id": row[0],
                                        "name": row[1],
                                        "match_type": "similar_name",
                                        "similarity": round(float(row[3]), 4),
                                    }
                                    for row in similar
                                ],
                                code="possible_company_matches",
                            )
                    company_id = str(uuid.uuid4())
                    cursor.execute(
                        """INSERT INTO vc_companies
                           (id, organization_id, name, normalized_name, sector, stage,
                            geography, created_by)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                        (
                            company_id,
                            organization_id,
                            request["company_name"].strip(),
                            normalized,
                            request.get("sector"),
                            request.get("stage"),
                            request.get("geography"),
                            user_id,
                        ),
                    )
                else:
                    if not company_id:
                        raise ValueError("company_id is required for a new version or reevaluation")
                    cursor.execute(
                        "SELECT id, name FROM vc_companies WHERE organization_id = %s AND id = %s FOR UPDATE",
                        (organization_id, company_id),
                    )
                    company = cursor.fetchone()
                    if not company:
                        raise JobNotFoundError("Company not found")
                    canonical_normalized = _normalized_name(company[1])
                    if canonical_normalized != normalized:
                        if request.get("intent") != "new_deck_version" or not request.get("confirm_company_alias"):
                            raise ValueError("company_name does not match the selected company; confirm the alias before attaching it")
                        cursor.execute(
                            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                            (_company_identity_lock_key(organization_id, normalized),),
                        )
                        cursor.execute(
                            """SELECT id, name FROM vc_companies
                               WHERE organization_id=%s AND normalized_name=%s AND id<>%s
                               LIMIT 5""",
                            (organization_id, normalized, company_id),
                        )
                        canonical_name_conflicts = cursor.fetchall()
                        if canonical_name_conflicts:
                            raise DuplicateCompanyError(
                                [
                                    {"company_id": row[0], "name": row[1], "match_type": "exact_name", "similarity": 1.0}
                                    for row in canonical_name_conflicts
                                ],
                                code="company_alias_conflict",
                            )
                        cursor.execute(
                            """SELECT alias.company_id, company.name FROM vc_company_aliases AS alias
                               JOIN vc_companies AS company
                                 ON company.organization_id=alias.organization_id AND company.id=alias.company_id
                               WHERE alias.organization_id=%s AND alias.normalized_alias=%s""",
                            (organization_id, normalized),
                        )
                        existing_alias = cursor.fetchone()
                        if existing_alias and existing_alias[0] != company_id:
                            raise DuplicateCompanyError(
                                [{"company_id": existing_alias[0], "name": existing_alias[1],
                                  "match_type": "confirmed_alias", "similarity": 1.0}],
                                code="company_alias_conflict",
                            )
                        if not existing_alias:
                            cursor.execute(
                                """INSERT INTO vc_company_aliases
                                   (id, organization_id, company_id, alias, normalized_alias, created_by)
                                   VALUES (%s,%s,%s,%s,%s,%s)""",
                                (str(uuid.uuid4()), organization_id, company_id,
                                 request["company_name"].strip(), normalized, user_id),
                            )
                            cursor.execute(
                                """INSERT INTO vc_audit_events
                                   (id, organization_id, actor_user_id, action, metadata)
                                   VALUES (%s,%s,%s,'confirmed company alias',%s::jsonb)""",
                                (str(uuid.uuid4()), organization_id, user_id,
                                 json.dumps({"company_id": company_id, "alias": request["company_name"].strip()})),
                            )
                    company_id = company[0]

                cursor.execute(
                    """SELECT COALESCE(MAX(run_number), 0) + 1
                       FROM vc_evaluations WHERE organization_id = %s AND company_id = %s""",
                    (organization_id, company_id),
                )
                run_number = cursor.fetchone()[0]
                evaluation_id = str(uuid.uuid4())
                job_id = str(uuid.uuid4())
                evaluation_input = {
                    "founder_name": request["founder_name"].strip(),
                    "company_name": request["company_name"].strip(),
                    "deck_text": "" if request.get("artifact") else request["deck_text"],
                    "sector": request.get("sector"),
                    "stage": request.get("stage"),
                    "geography": request.get("geography"),
                    "external_processing_acknowledged": request["external_processing_acknowledged"],
                    "intent": request["intent"],
                    "confirmed_distinct_company": bool(request.get("confirmed_distinct_company", False)),
                }
                source_evidence = None
                if signal_row:
                    source_name = str(signal_row[1])
                    title = str(signal_row[2])
                    summary = str(signal_row[4] or "")
                    excerpt = (title + ("\n" + summary if summary else ""))[:4000]
                    source_url = safe_public_http_url(signal_row[3])
                    observed_at = signal_row[5]
                    observed_at_iso = observed_at.isoformat() if hasattr(observed_at, "isoformat") else str(observed_at)
                    source_evidence = {
                        "evidence_id": str(uuid.uuid4()),
                        "source": source_name,
                        "title": title,
                        "url": source_url or "",
                        "content": excerpt,
                        "collected_at": observed_at_iso,
                        "confidence": 0.0,
                        "provenance": "retrieved_observation",
                    }
                    evaluation_input["source_signal_id"] = signal_row[0]
                    evaluation_input["source_evidence"] = [source_evidence]
                artifact = request.get("artifact")
                if artifact:
                    evaluation_input["artifact_id"] = artifact["id"]
                try:
                    cursor.execute("SELECT vc_require_evaluation_allowance(%s)", (organization_id,))
                except Exception as exc:
                    if getattr(exc, "sqlstate", None) == "VCE01":
                        raise MonthlyLimitReached(exc.diag.message_primary) from exc
                    raise
                cursor.execute(
                    """INSERT INTO vc_evaluations
                       (id, organization_id, company_id, run_number, status, input_json, created_by)
                       VALUES (%s, %s, %s, %s, 'queued', %s::jsonb, %s)""",
                    (evaluation_id, organization_id, company_id, run_number, json.dumps(evaluation_input), user_id),
                )
                if signal_row and source_evidence:
                    cursor.execute(
                        """INSERT INTO vc_evidence
                             (id,organization_id,evaluation_id,source_category,source_name,source_url,
                              excerpt,observed_at,provenance,confidence,provider_payload)
                           VALUES (%s,%s,%s,'sourcing_signal',%s,%s,%s,%s,'retrieved_observation',NULL,%s::jsonb)""",
                        (source_evidence["evidence_id"], organization_id, evaluation_id, source_evidence["source"],
                         source_evidence["url"] or None, source_evidence["content"], signal_row[5],
                         json.dumps({"signal_id": signal_row[0]})),
                    )
                    cursor.execute(
                        """UPDATE vc_signals SET promoted_company_id=%s,promoted_evaluation_id=%s,
                                  promoted_by=%s,promoted_at=now()
                           WHERE organization_id=%s AND id=%s AND status='accepted'
                             AND promoted_company_id IS NULL AND promoted_evaluation_id IS NULL""",
                        (company_id, evaluation_id, user_id, organization_id, signal_row[0]),
                    )
                    if cursor.rowcount != 1:
                        raise SignalNotPromotableError("Signal promotion was changed by another request; reload before trying again")
                if artifact:
                    cursor.execute(
                        """INSERT INTO vc_artifacts
                             (id,organization_id,evaluation_id,artifact_type,object_key,content_type,
                              byte_size,sha256,original_filename)
                           VALUES (%s,%s,%s,'pitch_deck',%s,%s,%s,%s,%s)""",
                        (artifact["id"], organization_id, evaluation_id, artifact["object_key"],
                         artifact["content_type"], artifact["byte_size"], artifact["sha256"],
                         artifact["filename"]),
                    )
                    cursor.execute("UPDATE vc_storage_reservations SET status='committed',artifact_id=%s WHERE organization_id=%s AND idempotency_key=%s AND status='reserved'", (artifact["id"], organization_id, idempotency_key))
                    for page in artifact["pages"]:
                        cursor.execute(
                            """INSERT INTO vc_artifact_pages
                                 (id,organization_id,artifact_id,page_number,extracted_text,extraction_method)
                               VALUES (%s,%s,%s,%s,%s,%s)""",
                            (str(uuid.uuid4()), organization_id, artifact["id"],
                             page["page_number"], page["text"], page.get("extraction_method", "selectable_text")),
                        )
                job_payload = {
                    "company_id": company_id,
                    "evaluation_id": evaluation_id,
                    "request_fingerprint": request_fingerprint,
                    "artifact_id": artifact["id"] if artifact else None,
                    "source_signal_id": signal_row[0] if signal_row else None,
                }
                cursor.execute(
                    """INSERT INTO vc_jobs
                       (id, organization_id, job_type, idempotency_key, status, payload, created_by)
                       VALUES (%s, %s, 'evaluation', %s, 'queued', %s::jsonb, %s)""",
                    (job_id, organization_id, idempotency_key, json.dumps(job_payload), user_id),
                )
                cursor.execute(
                    """INSERT INTO vc_job_stages
                       (id, organization_id, job_id, stage_key, status)
                       VALUES (%s, %s, %s, 'thesis_gate', 'queued')""",
                    (str(uuid.uuid4()), organization_id, job_id),
                )
                cursor.execute(
                    """INSERT INTO vc_job_events (organization_id, job_id, event_type, payload)
                       VALUES (%s, %s, 'queued', %s::jsonb)""",
                    (organization_id, job_id, json.dumps({"stage": "thesis_gate"})),
                )
                cursor.execute(
                    """INSERT INTO vc_audit_events
                         (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'submitted evaluation', %s::jsonb)""",
                    (
                        str(uuid.uuid4()), organization_id, user_id,
                        json.dumps({
                            "company_id": company_id,
                            "evaluation_id": evaluation_id,
                            "job_id": job_id,
                            "intent": request["intent"],
                            "external_processing_acknowledged": request["external_processing_acknowledged"],
                            "confirmed_distinct_company": bool(request.get("confirmed_distinct_company", False)),
                            "source_signal_id": signal_row[0] if signal_row else None,
                        }),
                    ),
                )
                return {
                    "job_id": job_id,
                    "company_id": company_id,
                    "evaluation_id": evaluation_id,
                    "replayed": False,
                }

    def enqueue_sourcing_preview(
        self,
        *,
        organization_id: str,
        user_id: str,
        idempotency_key: str,
        query: str,
        sources: list[str],
        max_results: int,
    ) -> dict[str, Any]:
        """Persist a sourcing scan before acknowledging the request."""
        normalized_query = " ".join(query.split())
        normalized_sources = list(dict.fromkeys(source.strip().lower() for source in sources))
        max_results = max(1, min(int(max_results), 25))
        request_data = {
            "query": normalized_query,
            "sources": normalized_sources,
            "max_results": max_results,
        }
        fingerprint = hashlib.sha256(
            json.dumps(request_data, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        payload = {**request_data, "request_fingerprint": fingerprint}
        with tenant_connection(organization_id, user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (f"{organization_id}:{idempotency_key}",),
                )
                cursor.execute(
                    """SELECT id, job_type, payload FROM vc_jobs
                       WHERE organization_id=%s AND idempotency_key=%s LIMIT 1""",
                    (organization_id, idempotency_key),
                )
                existing = cursor.fetchone()
                if existing:
                    existing_payload = existing[2] if isinstance(existing[2], dict) else json.loads(existing[2])
                    if existing[1] != "sourcing_preview" or existing_payload.get("request_fingerprint") != fingerprint:
                        raise IdempotencyConflictError(
                            "This Idempotency-Key was already used with a different request"
                        )
                    return {"job_id": existing[0], "replayed": True}

                try:
                    rate_limit = int(os.getenv("VC_BRAIN_MAX_SOURCING_SCANS_PER_USER_PER_HOUR", "20"))
                except ValueError:
                    rate_limit = 20
                rate_limit = max(1, min(rate_limit, 200))
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (f"{organization_id}:sourcing-rate:{user_id}",),
                )
                cursor.execute(
                    """SELECT count(*) FROM vc_jobs
                       WHERE organization_id=%s AND created_by=%s AND job_type='sourcing_preview'
                         AND created_at >= now()-interval '1 hour'""",
                    (organization_id, user_id),
                )
                if cursor.fetchone()[0] >= rate_limit:
                    raise RateLimitExceeded()

                job_id = str(uuid.uuid4())
                cursor.execute(
                    """INSERT INTO vc_jobs
                       (id,organization_id,job_type,idempotency_key,status,payload,created_by)
                       VALUES (%s,%s,'sourcing_preview',%s,'queued',%s::jsonb,%s)""",
                    (job_id, organization_id, idempotency_key, json.dumps(payload), user_id),
                )
                cursor.execute(
                    """INSERT INTO vc_job_stages(id,organization_id,job_id,stage_key,status)
                       VALUES (%s,%s,%s,'sources','queued')""",
                    (str(uuid.uuid4()), organization_id, job_id),
                )
                cursor.execute(
                    """INSERT INTO vc_job_events(organization_id,job_id,event_type,payload)
                       VALUES (%s,%s,'queued',%s::jsonb)""",
                    (organization_id, job_id, json.dumps({"stage": "sources"})),
                )
                cursor.execute(
                    """INSERT INTO vc_audit_events(id,organization_id,actor_user_id,action,metadata)
                       VALUES (%s,%s,%s,'queued sourcing preview',%s::jsonb)""",
                    (str(uuid.uuid4()), organization_id, user_id,
                     json.dumps({"job_id": job_id, "sources": normalized_sources})),
                )
                return {"job_id": job_id, "replayed": False}

    def get_status(self, organization_id: str, user_id: str, job_id: str) -> dict[str, Any]:
        with tenant_connection(organization_id, user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT id, status, current_stage, failure_code, failure_detail,
                              created_at, started_at, completed_at, attempt_count, max_attempts, job_type, created_by
                       FROM vc_jobs WHERE organization_id = %s AND id = %s
                         AND (job_type NOT IN ('sourcing_preview','semantic_index') OR created_by = %s)""",
                    (organization_id, job_id, user_id),
                )
                row = cursor.fetchone()
                if not row:
                    raise JobNotFoundError("Job not found")
                cursor.execute(
                    """SELECT stage_key, status, failure_code, started_at, completed_at, duration_ms
                       FROM vc_job_stages WHERE organization_id = %s AND job_id = %s
                       ORDER BY stage_key""",
                    (organization_id, job_id),
                )
                stages = [
                    {
                        "stage": stage[0], "status": stage[1], "failure_code": stage[2],
                        "started_at": stage[3], "completed_at": stage[4], "duration_ms": stage[5],
                    }
                    for stage in cursor.fetchall()
                ]
        return {
            "job_id": row[0], "status": row[1], "current_stage": row[2],
            "job_type": row[10],
            "failure": {"code": row[3], "detail": row[4]} if row[3] else None,
            "created_at": row[5], "started_at": row[6], "completed_at": row[7], "stages": stages,
            "progress": (
                sum(stage["status"] in {"succeeded", "partial", "skipped"} for stage in stages) / len(stages)
                if stages else 0.0
            ),
            "recovery_actions": (
                ["cancel"] if row[1] in {"queued", "running"}
                and (row[10] != "sourcing_preview" or row[11] == user_id)
                else ["retry"] if row[1] in {"awaiting_review", "partial", "failed"}
                and row[8] < row[9] and (row[10] != "sourcing_preview" or row[11] == user_id)
                else []
            ),
        }

    def list_recent(self, organization_id: str, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        if not 1 <= limit <= 50:
            raise ValueError("limit must be between 1 and 50")
        with tenant_connection(organization_id, user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT id, status, current_stage, failure_code, failure_detail,
                              created_at, started_at, completed_at, attempt_count, max_attempts, job_type, created_by
                       FROM vc_jobs WHERE organization_id = %s
                         AND (job_type NOT IN ('sourcing_preview','semantic_index') OR created_by = %s)
                       ORDER BY created_at DESC, id DESC LIMIT %s""",
                    (organization_id, user_id, limit),
                )
                rows = cursor.fetchall()
                ids = [row[0] for row in rows]
                stage_map: dict[str, list[dict[str, Any]]] = {job_id: [] for job_id in ids}
                if ids:
                    placeholders = ",".join(["%s"] * len(ids))
                    cursor.execute(
                        f"""SELECT job_id, stage_key, status, failure_code, started_at,
                                   completed_at, duration_ms
                            FROM vc_job_stages WHERE organization_id = %s
                              AND job_id IN ({placeholders}) ORDER BY stage_key""",
                        (organization_id, *ids),
                    )
                    for stage in cursor.fetchall():
                        stage_map[stage[0]].append({
                            "stage": stage[1], "status": stage[2], "failure_code": stage[3],
                            "started_at": stage[4], "completed_at": stage[5], "duration_ms": stage[6],
                        })
        result = []
        for row in rows:
            stages = stage_map[row[0]]
            result.append({
                "job_id": row[0], "status": row[1], "current_stage": row[2],
                "job_type": row[10],
                "failure": {"code": row[3], "detail": row[4]} if row[3] else None,
                "created_at": row[5], "started_at": row[6], "completed_at": row[7],
                "stages": stages,
                "progress": (
                    sum(stage["status"] in {"succeeded", "partial", "skipped"} for stage in stages) / len(stages)
                    if stages else 0.0
                ),
                "recovery_actions": (
                    ["cancel"] if row[1] in {"queued", "running"}
                    and (row[10] != "sourcing_preview" or row[11] == user_id)
                    else ["retry"] if row[1] in {"awaiting_review", "partial", "failed"}
                    and row[8] < row[9] and (row[10] != "sourcing_preview" or row[11] == user_id)
                    else []
                ),
            })
        return result

    def get_latest_checkpoint(self, lease: JobLease) -> dict[str, Any] | None:
        with tenant_connection(lease.organization_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT stage.checkpoint
                       FROM vc_job_events AS event
                       JOIN vc_job_stages AS stage
                         ON stage.organization_id = event.organization_id
                        AND stage.job_id = event.job_id
                        AND stage.stage_key = event.payload->>'stage'
                       WHERE event.organization_id = %s AND event.job_id = %s
                         AND event.event_type = 'stage_updated'
                         AND event.payload->>'status' IN ('succeeded', 'partial', 'failed')
                         AND stage.status IN ('succeeded', 'partial', 'failed')
                       ORDER BY event.cursor DESC LIMIT 1""",
                    (lease.organization_id, lease.job_id),
                )
                row = cursor.fetchone()
        if not row:
            return None
        value = row[0]
        return value if isinstance(value, dict) else json.loads(value)

    def get_stage_checkpoint(self, lease: JobLease, stage_key: str) -> dict[str, Any] | None:
        with tenant_connection(lease.organization_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT checkpoint FROM vc_job_stages
                       WHERE organization_id=%s AND job_id=%s AND stage_key=%s""",
                    (lease.organization_id, lease.job_id, stage_key),
                )
                row = cursor.fetchone()
        if not row:
            return None
        return row[0] if isinstance(row[0], dict) else json.loads(row[0])

    def complete_sourcing_preview(
        self,
        *,
        lease: JobLease,
        actor_user_id: str,
        preview_id: str,
        signals: list[dict[str, Any]],
        errors: dict[str, str],
        usage,
        status: str,
        failure_code: str | None,
        failure_detail: str | None,
    ) -> None:
        """Atomically retain the actor-bound preview, settle usage, and finish its job."""
        if lease.job_type != "sourcing_preview" or status not in {"succeeded", "partial", "awaiting_review"}:
            raise ValueError("Invalid sourcing preview completion")
        with tenant_connection(lease.organization_id) as connection:
            with connection.cursor() as cursor:
                if usage is not None:
                    cursor.execute(
                        """SELECT vc_settle_evaluation_usage(
                             %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (lease.organization_id, lease.job_id, lease.attempt_count,
                         lease.worker_id, lease.fencing_token, usage.settlement_usd,
                         usage.actual_cost_estimate_usd,
                         usage.uncertain_outcome or bool(usage.unmetered_calls),
                         usage.prompt_tokens, usage.completion_tokens,
                         usage.provider_calls, usage.search_queries),
                    )
                cursor.execute(
                    """INSERT INTO vc_signal_previews
                         (organization_id,preview_id,actor_user_id,signals,expires_at,job_id,errors,usage)
                       VALUES (%s,%s,%s,%s::jsonb,now()+interval '20 minutes',%s,%s::jsonb,%s::jsonb)
                       ON CONFLICT (organization_id,preview_id) DO UPDATE SET
                         actor_user_id=EXCLUDED.actor_user_id, signals=EXCLUDED.signals,
                         expires_at=EXCLUDED.expires_at, job_id=EXCLUDED.job_id,
                         errors=EXCLUDED.errors, usage=EXCLUDED.usage""",
                    (lease.organization_id, preview_id, actor_user_id, json.dumps(signals),
                     lease.job_id, json.dumps(errors), json.dumps(usage.to_dict() if usage else {})),
                )
                stage_status = "succeeded" if status == "succeeded" else "partial"
                cursor.execute(
                    """UPDATE vc_job_stages SET status=%s, failure_code=%s, completed_at=now()
                       WHERE organization_id=%s AND job_id=%s AND stage_key='sources'""",
                    (stage_status, failure_code, lease.organization_id, lease.job_id),
                )
                cursor.execute(
                    """UPDATE vc_jobs SET status=%s, failure_code=%s, failure_detail=%s,
                       completed_at=now(), lease_owner=NULL, lease_expires_at=NULL
                       WHERE organization_id=%s AND id=%s AND job_type='sourcing_preview'
                         AND status='running' AND lease_owner=%s AND fencing_token=%s
                         AND lease_expires_at>now()""",
                    (status, failure_code, failure_detail, lease.organization_id, lease.job_id,
                     lease.worker_id, lease.fencing_token),
                )
                if cursor.rowcount != 1:
                    raise StaleLeaseError("Worker lease expired or was superseded")
                cursor.execute(
                    """INSERT INTO vc_job_events(organization_id,job_id,event_type,payload)
                       VALUES (%s,%s,%s,%s::jsonb)""",
                    (lease.organization_id, lease.job_id, status,
                     json.dumps({"stage": "sources", "signal_count": len(signals),
                                 "unavailable_sources": sorted(errors)})),
                )

    def load_evaluation_work(self, lease: JobLease) -> dict[str, Any]:
        """Load the tenant-owned immutable intake and resumable stage snapshots."""
        evaluation_id = lease.payload.get("evaluation_id")
        if not isinstance(evaluation_id, str):
            raise JobNotFoundError("Evaluation job is missing its evaluation identifier")
        with tenant_connection(lease.organization_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT input_json, status, company_id, run_number FROM vc_evaluations
                       WHERE organization_id = %s AND id = %s""",
                    (lease.organization_id, evaluation_id),
                )
                evaluation = cursor.fetchone()
                if not evaluation:
                    raise JobNotFoundError("Evaluation not found")
                cursor.execute(
                    "SELECT thesis_summary FROM vc_organizations WHERE id = %s",
                    (lease.organization_id,),
                )
                thesis_row = cursor.fetchone()
                cursor.execute(
                    """SELECT result_json FROM vc_evaluations
                       WHERE organization_id = %s AND company_id = %s
                         AND run_number < %s AND result_json IS NOT NULL
                       ORDER BY run_number DESC LIMIT 1""",
                    (lease.organization_id, evaluation[2], evaluation[3]),
                )
                previous_row = cursor.fetchone()
                cursor.execute(
                    """SELECT stage_key, status, checkpoint,
                              COALESCE(checkpointed_at, completed_at, started_at)
                       FROM vc_job_stages
                       WHERE organization_id = %s AND job_id = %s""",
                    (lease.organization_id, lease.job_id),
                )
                stages = cursor.fetchall()
                page_rows = []
                artifact_row = None
                artifact_id = lease.payload.get("artifact_id")
                if artifact_id:
                    cursor.execute(
                        """SELECT object_key, content_type, byte_size, sha256 FROM vc_artifacts
                           WHERE organization_id=%s AND id=%s AND evaluation_id=%s""",
                        (lease.organization_id, artifact_id, evaluation_id),
                    )
                    artifact_row = cursor.fetchone()
                    cursor.execute(
                        """SELECT page_number, extracted_text, extraction_method FROM vc_artifact_pages
                           WHERE organization_id=%s AND artifact_id=%s ORDER BY page_number""",
                        (lease.organization_id, artifact_id),
                    )
                    page_rows = cursor.fetchall()
        intake = evaluation[0] if isinstance(evaluation[0], dict) else json.loads(evaluation[0])
        if page_rows:
            intake["source_pages"] = [
                {"page_number": row[0], "text": row[1], "extraction_method": row[2]} for row in page_rows
            ]
            intake["deck_text"] = "\n\n".join(
                f"[Page {row[0]}]\n{row[1]}" for row in page_rows
            )
        previous = None
        if previous_row:
            previous = previous_row[0] if isinstance(previous_row[0], dict) else json.loads(previous_row[0])
        return {
            "evaluation_id": evaluation_id,
            "input": intake,
            "evaluation_status": evaluation[1],
            "previous_result": previous,
            "thesis_summary": (thesis_row[0] if thesis_row else "") or "",
            "stages": {
                row[0]: {
                    "status": row[1],
                    "checkpoint": row[2] if isinstance(row[2], dict) else json.loads(row[2]),
                    "checkpointed_at": row[3],
                }
                for row in stages
            },
            "artifact": ({"object_key": artifact_row[0], "content_type": artifact_row[1],
                          "byte_size": artifact_row[2], "sha256": artifact_row[3]}
                         if artifact_row else None),
        }

    def reserve_evaluation_budget(self, lease: JobLease, estimated_usd: str) -> bool:
        with tenant_connection(lease.organization_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT vc_reserve_evaluation_usage(%s, %s, %s, %s, %s, %s)",
                    (
                        lease.organization_id, lease.job_id, lease.attempt_count,
                        lease.worker_id, lease.fencing_token, estimated_usd,
                    ),
                )
                row = cursor.fetchone()
        return bool(row and row[0])

    def settle_evaluation_usage(self, lease: JobLease, usage) -> None:
        """Settle known usage before retrying a stage with no uncheckpointed calls."""
        if usage.uncertain_outcome or usage.unmetered_calls:
            raise ValueError("Uncertain provider usage must be settled through explicit review")
        with tenant_connection(lease.organization_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT vc_settle_evaluation_usage(
                         %s,%s,%s,%s,%s,%s,%s,false,%s,%s,%s,%s)""",
                    (lease.organization_id, lease.job_id, lease.attempt_count,
                     lease.worker_id, lease.fencing_token, usage.settlement_usd,
                     usage.actual_cost_estimate_usd, usage.prompt_tokens,
                     usage.completion_tokens, usage.provider_calls, usage.search_queries),
                )

    def enqueue_due_watchlist_refreshes(self, organization_id: str, limit: int = 20) -> int:
        """Advance due watchlists and enqueue one durable refresh job per entry."""
        if not 1 <= limit <= 100:
            raise ValueError("watchlist enqueue limit must be between 1 and 100")
        with tenant_connection(organization_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """WITH due AS (
                         SELECT watch.id, watch.company_id, watch.added_by
                         FROM vc_watchlists AS watch
                         JOIN vc_organizations AS organization ON organization.id=watch.organization_id
                         WHERE watch.organization_id = %s AND organization.deleted_at IS NULL
                           AND (watch.next_refresh_at IS NULL OR watch.next_refresh_at <= now())
                         ORDER BY watch.next_refresh_at NULLS FIRST, watch.created_at, watch.id
                         FOR UPDATE SKIP LOCKED
                         LIMIT %s
                       ), scheduled AS (
                         UPDATE vc_watchlists AS watch
                         SET next_refresh_at = now() + make_interval(secs => watch.refresh_interval_seconds)
                         FROM due
                         WHERE watch.organization_id = %s AND watch.id = due.id
                         RETURNING watch.id, watch.company_id, watch.added_by, watch.next_refresh_at
                       )
                       SELECT id, company_id, added_by, next_refresh_at FROM scheduled""",
                    (organization_id, limit, organization_id),
                )
                due_rows = cursor.fetchall()
                for watchlist_id, company_id, user_id, next_refresh_at in due_rows:
                    job_id = str(uuid.uuid4())
                    idempotency_key = f"watchlist:{watchlist_id}:{next_refresh_at.isoformat()}"
                    payload = {
                        "watchlist_id": watchlist_id,
                        "company_id": company_id,
                    }
                    cursor.execute(
                        """INSERT INTO vc_jobs
                             (id, organization_id, job_type, idempotency_key, status, payload, created_by)
                           VALUES (%s, %s, 'watchlist_refresh', %s, 'queued', %s::jsonb, %s)
                           ON CONFLICT (organization_id, idempotency_key) DO NOTHING""",
                        (job_id, organization_id, idempotency_key,
                         json.dumps(payload), user_id),
                    )
        return len(due_rows)

    def retry_later(
        self,
        lease: JobLease,
        *,
        failure_code: str,
        failure_detail: str,
        delay_seconds: int,
    ) -> bool:
        delay_seconds = max(5, min(900, delay_seconds))
        with tenant_connection(lease.organization_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """UPDATE vc_jobs SET status = 'queued', failure_code = %s, failure_detail = %s,
                              available_at = now() + (%s * interval '1 second'),
                              lease_owner = NULL, lease_expires_at = NULL, heartbeat_at = NULL
                       WHERE id = %s AND organization_id = %s AND status = 'running'
                         AND attempt_count < max_attempts AND lease_owner = %s
                         AND fencing_token = %s AND lease_expires_at > now()
                       RETURNING id, job_type""",
                    (
                        failure_code, failure_detail, delay_seconds, lease.job_id,
                        lease.organization_id, lease.worker_id, lease.fencing_token,
                    ),
                )
                updated = cursor.fetchone()
                if updated:
                    cursor.execute(
                        """INSERT INTO vc_job_events (organization_id, job_id, event_type, payload)
                           VALUES (%s, %s, 'retry_scheduled', %s::jsonb)""",
                        (
                            lease.organization_id, lease.job_id,
                            json.dumps({"failure_code": failure_code, "delay_seconds": delay_seconds}),
                        ),
                    )
                    cursor.execute(
                        """UPDATE vc_evaluations AS evaluation SET status = 'queued', completed_at = NULL
                           FROM vc_jobs AS job
                           WHERE job.organization_id = %s AND job.id = %s
                             AND job.job_type = 'evaluation'
                             AND evaluation.organization_id = job.organization_id
                             AND evaluation.id = job.payload->>'evaluation_id'""",
                        (lease.organization_id, lease.job_id),
                    )
        return bool(updated)

    def retry(self, organization_id: str, user_id: str, job_id: str) -> bool:
        with tenant_connection(organization_id, user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """UPDATE vc_jobs SET status = 'queued', failure_code = NULL, failure_detail = NULL,
                              current_stage = NULL, available_at = now(), completed_at = NULL
                       WHERE organization_id = %s AND id = %s
                         AND (job_type NOT IN ('sourcing_preview','semantic_index') OR created_by = %s)
                         AND job_type IN ('evaluation', 'sourcing_preview', 'semantic_index', 'organization_export')
                         AND status IN ('awaiting_review', 'partial', 'failed')
                         AND attempt_count < max_attempts
                       RETURNING id, job_type""",
                    (organization_id, job_id, user_id),
                )
                updated = cursor.fetchone()
                if updated:
                    retried_id, job_type = updated
                    cursor.execute(
                        """INSERT INTO vc_job_events (organization_id, job_id, event_type)
                           VALUES (%s, %s, 'retry_requested')""",
                        (organization_id, retried_id),
                    )
                    if job_type == "evaluation":
                        cursor.execute(
                            """UPDATE vc_evaluations AS evaluation SET status = 'queued', completed_at = NULL
                               FROM vc_jobs AS job
                               WHERE job.organization_id = %s AND job.id = %s
                                 AND evaluation.organization_id = job.organization_id
                                 AND evaluation.id = job.payload->>'evaluation_id'""",
                            (organization_id, job_id),
                        )
                    elif job_type == "sourcing_preview":
                        cursor.execute(
                            """UPDATE vc_job_stages SET status='queued', failure_code=NULL,
                               checkpoint=checkpoint-'in_progress_source', started_at=NULL,
                               completed_at=NULL WHERE organization_id=%s AND job_id=%s AND stage_key='sources'""",
                            (organization_id, job_id),
                        )
                        cursor.execute(
                            "DELETE FROM vc_signal_previews WHERE organization_id=%s AND job_id=%s",
                            (organization_id, job_id),
                        )
                    elif job_type == "semantic_index":
                        cursor.execute(
                            """UPDATE vc_job_stages SET status='queued',failure_code=NULL,started_at=NULL,
                                      completed_at=NULL,duration_ms=NULL
                               WHERE organization_id=%s AND job_id=%s AND stage_key='embedding'""",
                            (organization_id, job_id),
                        )
                    else:
                        cursor.execute(
                            """UPDATE vc_job_stages SET status='queued',failure_code=NULL,started_at=NULL,
                                      completed_at=NULL WHERE organization_id=%s AND job_id=%s AND stage_key='snapshot'""",
                            (organization_id, job_id),
                        )
                    action = {
                        "evaluation": "retried evaluation job",
                        "sourcing_preview": "retried sourcing preview job",
                        "semantic_index": "retried semantic index job",
                        "organization_export": "retried organization export job",
                    }[job_type]
                    cursor.execute(
                        """INSERT INTO vc_audit_events
                             (id, organization_id, actor_user_id, action, metadata)
                           VALUES (%s, %s, %s, %s, %s::jsonb)""",
                        (str(uuid.uuid4()), organization_id, user_id, action, json.dumps({"job_id": job_id})),
                    )
        return bool(updated)

    def get_events(
        self, organization_id: str, user_id: str, job_id: str, after_cursor: int
    ) -> list[dict[str, Any]]:
        with tenant_connection(organization_id, user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT 1 FROM vc_jobs WHERE organization_id=%s AND id=%s
                       AND (job_type NOT IN ('sourcing_preview','semantic_index') OR created_by=%s)""",
                    (organization_id, job_id, user_id),
                )
                if not cursor.fetchone():
                    raise JobNotFoundError("Job not found")
                cursor.execute(
                    """SELECT cursor, event_type, payload, created_at
                       FROM vc_job_events
                       WHERE organization_id = %s AND job_id = %s AND cursor > %s
                       ORDER BY cursor LIMIT 250""",
                    (organization_id, job_id, after_cursor),
                )
                rows = cursor.fetchall()
        return [
            {"cursor": row[0], "type": row[1], "payload": row[2], "created_at": row[3]}
            for row in rows
        ]

    def cancel(self, organization_id: str, user_id: str, job_id: str) -> bool:
        with tenant_connection(organization_id, user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """WITH target AS (
                           SELECT job.organization_id, job.id, job.job_type,
                                  (job.job_type = 'evaluation' AND EXISTS (
                                     SELECT 1 FROM vc_usage_reservations AS reservation
                                     WHERE reservation.organization_id = job.organization_id
                                       AND reservation.job_id = job.id
                                       AND reservation.provider = 'evaluation_attempt_' || job.attempt_count
                                       AND reservation.settled_usd IS NULL
                                   )) OR (job.job_type = 'semantic_index' AND
                                     vc_semantic_embedding_reservation_exists(
                                       job.organization_id, job.id || ':' || job.attempt_count
                                     )) AS provider_uncertain
                           FROM vc_jobs AS job
                           WHERE job.organization_id=%s AND job.id=%s
                             AND (job.job_type NOT IN ('sourcing_preview','semantic_index') OR job.created_by=%s)
                             AND job.status IN ('queued','running','awaiting_review')
                           FOR UPDATE
                       )
                       UPDATE vc_jobs AS job SET
                              status = CASE WHEN target.provider_uncertain THEN 'awaiting_review' ELSE 'cancelled' END,
                              failure_code = CASE WHEN target.provider_uncertain THEN 'provider_outcome_uncertain' ELSE NULL END,
                              failure_detail = CASE WHEN target.provider_uncertain AND target.job_type='semantic_index'
                                  THEN 'Cancellation stopped indexing, but embedding usage may already have occurred. Reserved spend was retained; review before retrying.'
                                  WHEN target.provider_uncertain THEN 'Cancellation stopped further work, but provider usage may already have occurred. Reserved spend was retained; review before retrying.'
                                  ELSE NULL END,
                              completed_at = now(), lease_owner = NULL, lease_expires_at = NULL
                       FROM target
                       WHERE job.organization_id=target.organization_id AND job.id=target.id
                       RETURNING job.id, job.job_type, job.status, job.attempt_count""",
                    (organization_id, job_id, user_id),
                )
                updated = cursor.fetchone()
                if updated:
                    job_type, final_status, attempt_count = updated[1], updated[2], updated[3]
                    if final_status == "awaiting_review" and job_type == "evaluation":
                        cursor.execute(
                            "SELECT vc_settle_cancelled_evaluation_uncertain(%s, %s, %s)",
                            (organization_id, job_id, attempt_count),
                        )
                    cursor.execute(
                        """INSERT INTO vc_job_events (organization_id, job_id, event_type)
                           VALUES (%s, %s, %s)""",
                        (organization_id, job_id, final_status),
                    )
                    cursor.execute(
                        """UPDATE vc_evaluations AS evaluation
                           SET status = CASE WHEN job.failure_code = 'provider_outcome_uncertain'
                                             THEN 'awaiting_review' ELSE 'cancelled' END,
                               completed_at = CASE WHEN job.failure_code = 'provider_outcome_uncertain'
                                                   THEN NULL ELSE now() END
                           FROM vc_jobs AS job
                           WHERE job.organization_id = %s AND job.id = %s
                             AND evaluation.organization_id = job.organization_id
                             AND evaluation.id = job.payload->>'evaluation_id'""",
                        (organization_id, job_id),
                    )
                    cursor.execute(
                        """INSERT INTO vc_audit_events
                             (id, organization_id, actor_user_id, action, metadata)
                           VALUES (%s, %s, %s, %s, %s::jsonb)""",
                        (str(uuid.uuid4()), organization_id, user_id,
                         {"evaluation": "cancelled evaluation job", "sourcing_preview": "cancelled sourcing preview job",
                          "semantic_index": "cancelled semantic index job",
                          "organization_export": "cancelled organization export job"}.get(job_type, "cancelled job"),
                         json.dumps({"job_id": job_id, "job_type": job_type})),
                    )
                return bool(updated)

    def claim_next(self, organization_id: str, worker_id: str, lease_seconds: int = 60) -> JobLease | None:
        """Atomically claim a queued or expired job this worker can execute."""
        if not 5 <= lease_seconds <= 900:
            raise ValueError("lease_seconds must be between 5 and 900")
        with tenant_connection(organization_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """WITH uncertain AS (
                         UPDATE vc_jobs AS job
                         SET status='awaiting_review', failure_code='provider_outcome_uncertain',
                             failure_detail='The worker lease expired with an unsettled provider reservation. Review before explicitly retrying.',
                             completed_at=now(), lease_owner=NULL, lease_expires_at=NULL
                         WHERE job.organization_id=%s AND job.job_type='evaluation'
                           AND job.status='running' AND job.lease_expires_at<=now()
                           AND EXISTS (
                             SELECT 1 FROM vc_usage_reservations AS reservation
                             WHERE reservation.organization_id=job.organization_id
                               AND reservation.job_id=job.id
                               AND reservation.provider='evaluation_attempt_' || job.attempt_count
                               AND reservation.settled_usd IS NULL
                           )
                         RETURNING job.organization_id,job.id,job.payload->>'evaluation_id' AS evaluation_id
                       ), evaluation_review AS (
                         UPDATE vc_evaluations AS evaluation
                         SET status='awaiting_review', completed_at=NULL
                         FROM uncertain
                         WHERE evaluation.organization_id=uncertain.organization_id
                           AND evaluation.id=uncertain.evaluation_id
                         RETURNING evaluation.organization_id,evaluation.id
                       )
                       INSERT INTO vc_job_events(organization_id,job_id,event_type,payload)
                       SELECT organization_id,id,'awaiting_review',
                              jsonb_build_object('failure_code','provider_outcome_uncertain',
                                                 'reason','expired_lease_with_unsettled_reservation')
                       FROM uncertain""",
                    (organization_id,),
                )
                cursor.execute(
                    """WITH uncertain AS (
                         UPDATE vc_jobs AS job
                         SET status='awaiting_review', failure_code='provider_outcome_uncertain',
                             failure_detail='The worker lease expired after an embedding reservation. Review provider usage before explicitly retrying.',
                             completed_at=now(), lease_owner=NULL, lease_expires_at=NULL
                         WHERE job.organization_id=%s AND job.job_type='semantic_index'
                           AND job.status='running' AND job.lease_expires_at<=now()
                           AND vc_semantic_embedding_reservation_exists(
                             job.organization_id, job.id || ':' || job.attempt_count
                           )
                         RETURNING job.organization_id,job.id
                       ), staged AS (
                         UPDATE vc_job_stages AS stage SET status='failed',failure_code='provider_outcome_uncertain',
                                completed_at=now()
                         FROM uncertain
                         WHERE stage.organization_id=uncertain.organization_id AND stage.job_id=uncertain.id
                           AND stage.stage_key='embedding'
                         RETURNING uncertain.organization_id,uncertain.id
                       )
                       INSERT INTO vc_job_events(organization_id,job_id,event_type,payload)
                       SELECT organization_id,id,'awaiting_review',
                              jsonb_build_object('failure_code','provider_outcome_uncertain',
                                                 'reason','expired_lease_with_embedding_reservation')
                       FROM staged""",
                    (organization_id,),
                )
                cursor.execute(
                    """WITH exhausted AS (
                         UPDATE vc_jobs SET status = CASE WHEN job_type='sourcing_preview' THEN 'awaiting_review' ELSE 'failed' END,
                                failure_code = 'lease_expired',
                              failure_detail = 'Maximum attempts exhausted after lease expiry',
                              completed_at = now(), lease_owner = NULL, lease_expires_at = NULL
                       WHERE organization_id = %s AND status = 'running'
                         AND job_type = ANY(%s)
                         AND lease_expires_at <= now() AND attempt_count >= max_attempts
                       RETURNING organization_id,id,job_type,created_by
                     )
                     INSERT INTO vc_signal_previews
                       (organization_id,preview_id,actor_user_id,signals,expires_at,job_id,errors,usage)
                     SELECT exhausted.organization_id, exhausted.id, exhausted.created_by,
                            COALESCE(stage.checkpoint->'signals','[]'::jsonb), now()+interval '20 minutes',
                            exhausted.id, COALESCE(stage.checkpoint->'errors','{}'::jsonb), '{}'::jsonb
                     FROM exhausted LEFT JOIN vc_job_stages AS stage
                       ON stage.organization_id=exhausted.organization_id AND stage.job_id=exhausted.id
                      AND stage.stage_key='sources'
                     WHERE exhausted.job_type='sourcing_preview' AND exhausted.created_by IS NOT NULL
                     ON CONFLICT (organization_id,preview_id) DO UPDATE SET
                       signals=EXCLUDED.signals, errors=EXCLUDED.errors, usage=EXCLUDED.usage,
                       expires_at=EXCLUDED.expires_at""",
                    (organization_id, list(CLAIMABLE_WORKER_JOB_TYPES)),
                )
                cursor.execute(
                    """UPDATE vc_jobs SET status = 'failed', failure_code = 'lease_expired',
                              failure_detail = 'Maximum attempts exhausted after lease expiry',
                              completed_at = now(), lease_owner = NULL, lease_expires_at = NULL
                       WHERE organization_id = %s AND status = 'running'
                         AND job_type = ANY(%s) AND job_type <> 'sourcing_preview'
                         AND lease_expires_at <= now() AND attempt_count >= max_attempts""",
                    (organization_id, list(CLAIMABLE_WORKER_JOB_TYPES)),
                )
                cursor.execute(
                    """WITH next_job AS (
                         SELECT id FROM vc_jobs
                         WHERE organization_id = %s AND job_type = ANY(%s)
                           AND attempt_count < max_attempts
                           AND ((status = 'queued' AND available_at <= now())
                             OR (status = 'running' AND lease_expires_at <= now()))
                         ORDER BY available_at, created_at
                         FOR UPDATE SKIP LOCKED LIMIT 1
                       )
                       UPDATE vc_jobs AS job
                       SET status = 'running', attempt_count = attempt_count + 1,
                           lease_owner = %s,
                           lease_expires_at = now() + (%s * interval '1 second'),
                           heartbeat_at = now(), fencing_token = fencing_token + 1,
                           started_at = COALESCE(started_at, now())
                       FROM next_job
                       WHERE job.id = next_job.id
                       RETURNING job.id, job.organization_id, job.job_type, job.payload,
                                 job.fencing_token, job.attempt_count, job.created_by""",
                    (organization_id, list(CLAIMABLE_WORKER_JOB_TYPES), worker_id, lease_seconds),
                )
                row = cursor.fetchone()
                if not row:
                    return None
                cursor.execute(
                    """INSERT INTO vc_job_events (organization_id, job_id, event_type, payload)
                       VALUES (%s, %s, 'claimed', %s::jsonb)""",
                    (organization_id, row[0], json.dumps({"attempt": row[5]})),
                )
        payload = row[3] if isinstance(row[3], dict) else json.loads(row[3])
        return JobLease(row[0], row[1], row[2], payload, worker_id, row[4], row[5], row[6])

    def heartbeat(self, lease: JobLease, lease_seconds: int = 60) -> None:
        if not 5 <= lease_seconds <= 900:
            raise ValueError("lease_seconds must be between 5 and 900")
        with tenant_connection(lease.organization_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """UPDATE vc_jobs SET heartbeat_at = now(),
                              lease_expires_at = now() + (%s * interval '1 second')
                       WHERE id = %s AND organization_id = %s AND status = 'running'
                         AND lease_owner = %s AND fencing_token = %s
                         AND lease_expires_at > now()""",
                    (lease_seconds, lease.job_id, lease.organization_id, lease.worker_id, lease.fencing_token),
                )
                if cursor.rowcount != 1:
                    raise StaleLeaseError("Worker lease expired or was superseded")

    def checkpoint(
        self,
        lease: JobLease,
        stage_key: str,
        status: str,
        checkpoint: dict[str, Any],
        *,
        failure_code: str | None = None,
        duration_ms: int | None = None,
    ) -> None:
        if status not in {"queued", "running", "succeeded", "partial", "failed", "skipped"}:
            raise ValueError("Invalid stage status")
        with tenant_connection(lease.organization_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """UPDATE vc_jobs SET current_stage = %s, heartbeat_at = now()
                       WHERE id = %s AND organization_id = %s AND status = 'running'
                         AND lease_owner = %s AND fencing_token = %s
                         AND lease_expires_at > now()""",
                    (stage_key, lease.job_id, lease.organization_id, lease.worker_id, lease.fencing_token),
                )
                if cursor.rowcount != 1:
                    raise StaleLeaseError("Worker lease expired or was superseded")
                cursor.execute(
                    """INSERT INTO vc_job_stages
                         (id, organization_id, job_id, stage_key, status, checkpoint,
                          failure_code, started_at, completed_at, duration_ms, checkpointed_at)
                       VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s,
                               CASE WHEN %s = 'running' THEN now() ELSE NULL END,
                               CASE WHEN %s IN ('succeeded', 'partial', 'failed', 'skipped') THEN now() ELSE NULL END,
                               %s, now())
                       ON CONFLICT (job_id, stage_key) DO UPDATE SET
                         status = EXCLUDED.status, checkpoint = EXCLUDED.checkpoint,
                         failure_code = EXCLUDED.failure_code,
                         started_at = COALESCE(vc_job_stages.started_at, EXCLUDED.started_at),
                         completed_at = EXCLUDED.completed_at,
                         duration_ms = EXCLUDED.duration_ms,
                         checkpointed_at = EXCLUDED.checkpointed_at""",
                    (
                        str(uuid.uuid4()), lease.organization_id, lease.job_id, stage_key, status,
                        json.dumps(checkpoint), failure_code, status, status, duration_ms,
                    ),
                )
                cursor.execute(
                    """INSERT INTO vc_job_events (organization_id, job_id, event_type, payload)
                       VALUES (%s, %s, 'stage_updated', %s::jsonb)""",
                    (
                        lease.organization_id, lease.job_id,
                        json.dumps({"stage": stage_key, "status": status, "failure_code": failure_code}),
                    ),
                )

    def finish(
        self,
        lease: JobLease,
        status: str,
        *,
        failure_code: str | None = None,
        failure_detail: str | None = None,
    ) -> None:
        if status not in {"awaiting_review", "succeeded", "partial", "failed", "cancelled"}:
            raise ValueError("Invalid terminal job status")
        with tenant_connection(lease.organization_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """UPDATE vc_jobs SET status = %s, failure_code = %s, failure_detail = %s,
                              completed_at = CASE WHEN %s IN ('succeeded', 'partial', 'failed', 'cancelled') THEN now() ELSE NULL END,
                              lease_owner = NULL, lease_expires_at = NULL
                       WHERE id = %s AND organization_id = %s AND status = 'running'
                         AND lease_owner = %s AND fencing_token = %s
                         AND lease_expires_at > now()""",
                    (
                        status, failure_code, failure_detail, status, lease.job_id,
                        lease.organization_id, lease.worker_id, lease.fencing_token,
                    ),
                )
                if cursor.rowcount != 1:
                    raise StaleLeaseError("Worker lease expired or was superseded")
                cursor.execute(
                    """INSERT INTO vc_job_events (organization_id, job_id, event_type, payload)
                       VALUES (%s, %s, %s, %s::jsonb)""",
                    (
                        lease.organization_id, lease.job_id, status,
                        json.dumps({"failure_code": failure_code}),
                    ),
                )
                if status in {"failed", "cancelled"} and lease.job_type == "evaluation":
                    cursor.execute(
                        """UPDATE vc_evaluations AS evaluation SET status = %s, completed_at = now()
                           FROM vc_jobs AS job
                           WHERE job.organization_id = %s AND job.id = %s
                             AND evaluation.organization_id = job.organization_id
                             AND evaluation.id = job.payload->>'evaluation_id'""",
                        (status, lease.organization_id, lease.job_id),
                    )

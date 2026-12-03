"""Bounded worker that snapshots one tenant and stores a short-lived export."""
from __future__ import annotations

import hashlib
import json
from typing import Any

from api.database import tenant_connection
from api.jobs import (
    ArtifactStorageQuotaExceeded,
    ArtifactStorageUnavailable,
    JobLease,
    OrganizationExportAdminRevoked,
    PostgresJobRepository,
    StaleLeaseError,
)
from api.organization_export import (
    EXPORT_TABLES,
    MAX_EXPORT_DATA_BYTES,
    build_organization_export_archive,
    normalize_export_row,
)
from api.private_storage import PrivateStorageError, SupabasePrivateStorage

MAX_PRIVATE_ARTIFACT_BYTES = 10 * 1024 * 1024
MAX_PRIVATE_TOTAL_BYTES = 50 * 1024 * 1024
MAX_EXPORT_BYTES = 100 * 1024 * 1024
MAX_EXPORT_ROWS = 500_000


def _load_organization_snapshot(organization_id: str, user_id: str) -> tuple[str, dict[str, list[dict[str, Any]]]]:
    """Read every allowlisted tenant table from one repeatable-read snapshot."""
    tables: dict[str, list[dict[str, Any]]] = {}
    row_count = 0
    data_bytes = 0
    with tenant_connection(organization_id, user_id, snapshot=True) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT role FROM vc_memberships WHERE organization_id=%s AND user_id=%s AND revoked_at IS NULL",
                (organization_id, user_id),
            )
            membership = cursor.fetchone()
            if not membership or membership[0] != "admin":
                raise OrganizationExportAdminRevoked("The export requester is no longer an organization admin")
            cursor.execute("SELECT transaction_timestamp()")
            generated_at = cursor.fetchone()[0].isoformat()
            for table in sorted(EXPORT_TABLES):
                remaining = MAX_EXPORT_ROWS - row_count + 1
                if table == "vc_organizations":
                    cursor.execute('SELECT * FROM "vc_organizations" WHERE id=%s LIMIT %s', (organization_id, remaining))
                elif table == "vc_users":
                    cursor.execute(
                        """SELECT users.* FROM vc_users AS users
                           JOIN vc_memberships AS membership ON membership.user_id=users.id
                           WHERE membership.organization_id=%s ORDER BY users.id LIMIT %s""",
                        (organization_id, remaining),
                    )
                else:
                    cursor.execute(f'SELECT * FROM "{table}" WHERE organization_id=%s LIMIT %s', (organization_id, remaining))
                columns = [column.name if hasattr(column, "name") else column[0] for column in cursor.description]
                rows: list[dict[str, Any]] = []
                while batch := cursor.fetchmany(1000):
                    row_count += len(batch)
                    if row_count > MAX_EXPORT_ROWS:
                        raise ValueError("Organization export exceeds the 500,000 row limit")
                    for values in batch:
                        row = normalize_export_row(dict(zip(columns, values, strict=True)))
                        data_bytes += len(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 1
                        if data_bytes > MAX_EXPORT_DATA_BYTES:
                            raise ValueError("serialized tenant data exceeds the 50 MB export limit")
                        rows.append(row)
                if rows:
                    tables[table] = rows
    return generated_at, tables


def _fail(jobs: PostgresJobRepository, lease: JobLease, code: str, detail: str) -> None:
    jobs.finish(lease, "failed", failure_code=code, failure_detail=detail)


def process_organization_export(lease: JobLease, jobs: PostgresJobRepository) -> None:
    if lease.job_type != "organization_export":
        raise ValueError("Not an organization export lease")
    export_id = lease.payload.get("export_id")
    if not isinstance(export_id, str) or not export_id:
        _fail(jobs, lease, "invalid_export_job", "The export job is missing its export record.")
        return

    try:
        storage = SupabasePrivateStorage.from_environment()
    except PrivateStorageError:
        _fail(jobs, lease, "private_storage_unavailable", "Private export storage is not configured.")
        return

    try:
        jobs.heartbeat(lease)
        jobs.checkpoint(lease, "snapshot", "running", {})
        jobs.prepare_organization_export_attempt(lease, storage=storage)
        generated_at, tables = _load_organization_snapshot(lease.organization_id, lease.created_by or "")
        jobs.checkpoint(lease, "snapshot", "succeeded", {"table_count": len(tables)})
        jobs.checkpoint(lease, "bundle", "running", {})
    except OrganizationExportAdminRevoked:
        _fail(jobs, lease, "export_admin_membership_revoked", "The administrator who requested this export no longer has access.")
        return
    except ValueError as exc:
        _fail(jobs, lease, "organization_export_size_limit", str(exc))
        return
    except Exception:  # noqa: BLE001 - no internal DB details belong in job output
        jobs.retry_later(
            lease, failure_code="organization_export_retryable",
            failure_detail="The organization snapshot could not be read; try again shortly.", delay_seconds=30,
        )
        return

    private_objects: dict[str, tuple[str, bytes]] = {}
    private_total = 0
    try:
        for artifact in tables.get("vc_artifacts", []):
            key = artifact.get("object_key")
            content_type = artifact.get("content_type")
            if not isinstance(key, str) or not isinstance(content_type, str):
                raise ValueError("Artifact metadata is incomplete")
            content = storage.download(key, max_bytes=MAX_PRIVATE_ARTIFACT_BYTES)
            if hashlib.sha256(content).hexdigest() != artifact.get("sha256"):
                raise ValueError("Artifact digest mismatch")
            private_total += len(content)
            if private_total > MAX_PRIVATE_TOTAL_BYTES:
                raise ValueError("Private artifacts exceed the 50 MB export limit")
            private_objects[key] = (content_type, content)
    except ValueError as exc:
        _fail(jobs, lease, "organization_export_integrity", str(exc))
        return
    except Exception:  # noqa: BLE001 - preserve job and offer safe retry on provider outages
        jobs.retry_later(
            lease, failure_code="organization_export_retryable",
            failure_detail="Organization export could not read one or more private artifacts", delay_seconds=30,
        )
        return

    try:
        archive = build_organization_export_archive(
            organization_id=lease.organization_id,
            generated_at=generated_at,
            tables=tables,
            private_objects=private_objects,
        )
    except ValueError as exc:
        _fail(jobs, lease, "organization_export_incomplete", str(exc))
        return
    if len(archive) > MAX_EXPORT_BYTES:
        _fail(jobs, lease, "organization_export_size_limit", "Organization export exceeds the 100 MB private bundle limit.")
        return
    jobs.checkpoint(lease, "bundle", "succeeded", {"byte_size": len(archive)})
    jobs.checkpoint(lease, "upload", "running", {})

    reservation_key = f"organization-export:{lease.job_id}:{lease.fencing_token}"
    digest = hashlib.sha256(archive).hexdigest()
    try:
        jobs.heartbeat(lease)
        jobs.reserve_artifact_storage(
            organization_id=lease.organization_id,
            user_id=lease.created_by or "",
            idempotency_key=reservation_key,
            fingerprint=digest,
            byte_size=len(archive),
        )
    except (ArtifactStorageUnavailable, ArtifactStorageQuotaExceeded) as exc:
        _fail(jobs, lease, "organization_export_storage_limit", str(exc))
        return
    except Exception:
        jobs.retry_later(
            lease, failure_code="organization_export_retryable",
            failure_detail="Export storage quota could not be reserved; try again shortly.", delay_seconds=30,
        )
        return

    organization_prefix = hashlib.sha256(lease.organization_id.encode("utf-8")).hexdigest()[:24]
    object_key = f"{organization_prefix}/exports/{lease.job_id}/{lease.fencing_token}.zip"
    publication_attempted = False
    try:
        jobs.set_artifact_storage_object_key(
            organization_id=lease.organization_id, user_id=lease.created_by or "",
            idempotency_key=reservation_key, object_key=object_key,
        )
        storage.upload(object_key, archive, "application/zip")
        publication_attempted = True
        jobs.complete_organization_export(
            lease, export_id=export_id, object_key=object_key, byte_size=len(archive),
            sha256=digest, reservation_key=reservation_key,
        )
        jobs.checkpoint(lease, "upload", "succeeded", {"byte_size": len(archive)})
        jobs.finish(lease, "succeeded")
    except OrganizationExportAdminRevoked:
        storage.delete_if_exists(object_key)
        jobs.cancel_artifact_storage_reservation(
            organization_id=lease.organization_id, user_id=lease.created_by or "", idempotency_key=reservation_key,
        )
        jobs.finish(lease, "cancelled", failure_code="export_admin_membership_revoked", failure_detail="The administrator who requested this export no longer has access.")
    except StaleLeaseError:
        if not publication_attempted:
            storage.delete_if_exists(object_key)
            jobs.cancel_artifact_storage_reservation(
                organization_id=lease.organization_id, user_id=lease.created_by or "", idempotency_key=reservation_key,
            )
    except Exception:  # noqa: BLE001
        # Once publication may have committed, preserve the object and quota
        # reservation: a lost database response must not leave a published
        # export row pointing at a deleted object. The next fenced attempt
        # clears any prior publication before rebuilding.
        if not publication_attempted:
            storage.delete_if_exists(object_key)
            jobs.cancel_artifact_storage_reservation(
                organization_id=lease.organization_id, user_id=lease.created_by or "", idempotency_key=reservation_key,
            )
        jobs.retry_later(
            lease, failure_code="organization_export_retryable",
            failure_detail="Private export upload or publication failed; try again shortly.", delay_seconds=30,
        )

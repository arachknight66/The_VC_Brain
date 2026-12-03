"""Serialization helpers for tenant-scoped organization exports."""
from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import date, datetime
from decimal import Decimal
from typing import Any


EXPORT_SCHEMA_VERSION = "vc-brain-organization-export-v1"
MAX_EXPORT_DATA_BYTES = 50 * 1024 * 1024
EXPORT_TABLES = frozenset({
    "vc_organizations", "vc_users", "vc_memberships", "vc_workspace_states",
    "vc_audit_events", "vc_invitations", "vc_companies", "vc_people",
    "vc_company_people", "vc_evaluations", "vc_evidence", "vc_claims",
    "vc_claim_evidence", "vc_artifacts", "vc_artifact_pages", "vc_jobs",
    "vc_job_stages", "vc_job_events", "vc_usage_reservations",
    "vc_organization_budgets", "vc_saved_searches", "vc_decision_scenarios", "vc_watchlists",
    "vc_watchlist_observations", "vc_notification_outbox", "vc_signals",
    "vc_import_mappings", "vc_signal_previews", "vc_company_notes",
    "vc_company_tasks", "vc_company_ratings", "vc_ic_decisions",
    "vc_memo_revisions", "vc_storage_reservations", "vc_company_aliases",
    "vc_tracked_metrics", "vc_metric_observations",
})
_SECRET_COLUMNS = frozenset({"token_hash", "encrypted_webhook", "webhook_url", "service_key"})


def _json_safe(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def normalize_export_row(raw_row: dict[str, Any]) -> dict[str, Any]:
    return _json_safe({key: value for key, value in raw_row.items() if key not in _SECRET_COLUMNS})


def serialize_export_row(row: dict[str, Any]) -> str:
    return json.dumps(normalize_export_row(row), ensure_ascii=False, separators=(",", ":"))


def build_organization_export_archive(
    *,
    organization_id: str,
    generated_at: str,
    tables: dict[str, list[dict[str, Any]]],
    private_objects: dict[str, tuple[str, bytes]],
) -> bytes:
    """Create a portable ZIP containing a tenant snapshot and its original decks.

    Database extraction and tenant authorization belong to the caller. This
    function enforces a strict table allowlist, strips credentials, and refuses
    rows that indicate a tenant-boundary mistake before any bytes are returned.
    """
    if not organization_id or len(organization_id) > 200:
        raise ValueError("invalid export organization")
    unsupported = set(tables) - EXPORT_TABLES
    if unsupported:
        raise ValueError(f"unsupported export table: {sorted(unsupported)[0]}")

    normalized: dict[str, list[dict[str, Any]]] = {}
    serialized_data_bytes = 0
    for table, rows in sorted(tables.items()):
        normalized_rows = []
        for raw_row in rows:
            row = dict(raw_row)
            row_tenant = row.get("organization_id")
            if row_tenant is not None and row_tenant != organization_id:
                raise ValueError("organization export contains a cross-tenant row")
            if table == "vc_organizations" and row.get("id") != organization_id:
                raise ValueError("organization export contains a cross-tenant organization")
            safe_row = normalize_export_row(row)
            serialized_data_bytes += len(json.dumps(safe_row, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 1
            if serialized_data_bytes > MAX_EXPORT_DATA_BYTES:
                raise ValueError("serialized tenant data exceeds the 50 MB export limit")
            normalized_rows.append(safe_row)
        if normalized_rows:
            normalized[table] = normalized_rows

    artifacts = normalized.get("vc_artifacts", [])
    archived_objects: list[tuple[str, str, bytes]] = []
    for index, artifact in enumerate(artifacts, start=1):
        object_key = artifact.get("object_key")
        if not isinstance(object_key, str) or object_key not in private_objects:
            raise ValueError("private artifact is unavailable; export was not completed")
        content_type, content = private_objects[object_key]
        artifact_id = re.sub(r"[^A-Za-z0-9_-]", "_", str(artifact.get("id") or index))[:96] or str(index)
        extension = re.sub(r"[^a-z0-9]", "", object_key.rsplit("/", 1)[-1].rsplit(".", 1)[-1].lower())[:8] or "bin"
        archived_objects.append((f"private/{index:04d}-{artifact_id}.{extension}", content_type, content))

    manifest = {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "organization_id": organization_id,
        "generated_at": generated_at,
        "tables": {table: len(rows) for table, rows in normalized.items()},
        "private_files": [
            {"archive_path": path, "content_type": content_type, "size_bytes": len(content)}
            for path, content_type, content in archived_objects
        ],
        "credentials_excluded": ["Slack webhook credentials", "invitation token hashes"],
    }
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        for table, rows in normalized.items():
            archive.writestr(f"data/{table}.jsonl", "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows))
        for path, _content_type, content in archived_objects:
            archive.writestr(path, content)
    return output.getvalue()

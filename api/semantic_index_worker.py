"""Durable worker for explicitly requested private summary embeddings."""
from __future__ import annotations

import json
import time
from typing import Any

from api.database import tenant_connection
from api.jobs import JobLease, PostgresJobRepository
from api import semantic_search


_FAILURES = {
    "disabled": (
        "semantic_embeddings_disabled",
        "Semantic indexing is disabled. Configure the provider, unit price, and explicit feature opt-in before retrying.",
    ),
    "budget_exhausted": (
        "budget_cap_exceeded",
        "Semantic indexing could not reserve provider spend within the platform and organization caps.",
    ),
    "uncertain": (
        "provider_outcome_uncertain",
        "The embedding provider may have processed this summary. Reserved spend was retained; review before retrying.",
    ),
    "provider_unavailable": (
        "embedding_provider_unavailable",
        "The embedding provider is unavailable. Review this job before making another paid attempt.",
    ),
    "invalid_vector": (
        "embedding_invalid_output",
        "The embedding provider returned an invalid vector. Review before retrying.",
    ),
    "indexed_persistence_failed": (
        "embedding_persistence_failed",
        "Provider usage was settled, but the vector could not be stored. Retry only after reviewing the recorded charge.",
    ),
}


def _selected_summary(lease: JobLease) -> tuple[str, str, str]:
    entity_type = lease.payload.get("entity_type")
    entity_id = lease.payload.get("entity_id")
    company_id = lease.payload.get("company_id")
    if entity_type not in {"company", "evaluation"}:
        raise ValueError("Unsupported semantic index entity type")
    if not all(isinstance(value, str) and value and len(value) <= 200 for value in (entity_id, company_id)):
        raise ValueError("Semantic index payload is malformed")
    if entity_type == "company" and entity_id != company_id:
        raise ValueError("Company index identifier does not match the selected company")

    with tenant_connection(lease.organization_id, lease.created_by or "") as connection:
        with connection.cursor() as cursor:
            if entity_type == "company":
                cursor.execute(
                    """SELECT name,sector,stage,geography,profile FROM vc_companies
                       WHERE organization_id=%s AND id=%s""",
                    (lease.organization_id, company_id),
                )
                row = cursor.fetchone()
                if not row:
                    raise LookupError("Company not found")
                summary = json.dumps({
                    "company_name": row[0], "sector": row[1], "stage": row[2],
                    "geography": row[3], "profile": row[4] or {},
                }, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                return entity_type, entity_id, summary

            cursor.execute(
                """SELECT result_json FROM vc_evaluations
                   WHERE organization_id=%s AND company_id=%s AND id=%s
                     AND status='succeeded' AND result_json IS NOT NULL""",
                (lease.organization_id, company_id, entity_id),
            )
            row = cursor.fetchone()
            if not row:
                raise LookupError("Completed evaluation not found for this company")
            result = row[0] if isinstance(row[0], dict) else json.loads(row[0])
            return entity_type, entity_id, json.dumps(
                result, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
            )


def process_semantic_index(lease: JobLease, jobs: PostgresJobRepository) -> None:
    if lease.job_type != "semantic_index":
        raise ValueError("Not a semantic index lease")
    started = time.monotonic()
    try:
        entity_type, entity_id, summary = _selected_summary(lease)
    except (LookupError, ValueError):
        jobs.checkpoint(lease, "embedding", "failed", {}, failure_code="semantic_index_source_unavailable")
        jobs.finish(
            lease, "failed", failure_code="semantic_index_source_unavailable",
            failure_detail="The selected company or completed evaluation is no longer available in this organization.",
        )
        return
    except Exception:  # noqa: BLE001 - no database internals belong in user-visible job state
        jobs.retry_later(
            lease, failure_code="semantic_index_retryable",
            failure_detail="The selected summary could not be loaded. Retry the indexing job shortly.",
            delay_seconds=30,
        )
        return

    jobs.checkpoint(lease, "embedding", "running", {"entity_type": entity_type})
    try:
        result: dict[str, Any] = semantic_search.index_summary(
            lease.organization_id,
            lease.created_by or "",
            entity_type=entity_type,
            entity_id=entity_id,
            company_id=lease.payload["company_id"],
            summary=summary,
            reservation_id=f"{lease.job_id}:{lease.attempt_count}",
        )
    except Exception:  # noqa: BLE001 - unexpected provider failures require deliberate retry
        result = {"status": "uncertain"}

    status = result.get("status") if isinstance(result, dict) else None
    elapsed_ms = max(0, round((time.monotonic() - started) * 1000))
    if status in {"indexed", "already_indexed"}:
        jobs.checkpoint(
            lease, "embedding", "succeeded",
            {"entity_type": entity_type, "entity_id": entity_id, "status": status},
            duration_ms=elapsed_ms,
        )
        jobs.finish(lease, "succeeded")
        return

    if status == "invalid_source":
        jobs.checkpoint(
            lease, "embedding", "failed", {"entity_type": entity_type, "status": status},
            failure_code="semantic_index_source_unavailable", duration_ms=elapsed_ms,
        )
        jobs.finish(
            lease, "failed", failure_code="semantic_index_source_unavailable",
            failure_detail="The selected company or evaluation changed before the private index could be written.",
        )
        return

    code, detail = _FAILURES.get(status, _FAILURES["uncertain"])
    jobs.checkpoint(
        lease, "embedding", "failed", {"entity_type": entity_type, "status": status or "unknown"},
        failure_code=code, duration_ms=elapsed_ms,
    )
    jobs.finish(lease, "awaiting_review", failure_code=code, failure_detail=detail)

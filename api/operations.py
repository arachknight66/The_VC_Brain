"""Tenant-scoped operational summaries for organization administrators."""
from __future__ import annotations

from typing import Any

from api.database import tenant_connection


def organization_operations_overview(organization_id: str, user_id: str) -> dict[str, Any]:
    """Return bounded queue, provider usage, and artifact storage summaries."""
    with tenant_connection(organization_id, user_id) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT
                     COUNT(*) FILTER (WHERE status='queued'),
                     COUNT(*) FILTER (WHERE status='running'),
                     COUNT(*) FILTER (WHERE status='awaiting_review'),
                     COUNT(*) FILTER (WHERE status='failed' AND completed_at >= now()-interval '7 days'),
                     COALESCE(EXTRACT(EPOCH FROM (now() -
                       (MIN(created_at) FILTER (WHERE status='queued')))), 0)::bigint
                   FROM vc_jobs WHERE organization_id=%s""",
                (organization_id,),
            )
            queue = cursor.fetchone()
            cursor.execute(
                """SELECT COALESCE(SUM(CASE WHEN reserved_at >= now()-interval '30 days'
                                             THEN COALESCE(settled_usd,0) ELSE 0 END),0),
                          COALESCE(SUM(CASE WHEN settled_usd IS NULL THEN estimated_usd ELSE 0 END),0)
                   FROM vc_usage_reservations
                   WHERE organization_id=%s""",
                (organization_id,),
            )
            usage = cursor.fetchone()
            cursor.execute(
                "SELECT settled_usd, reserved_usd, uncertain_count "
                "FROM vc_semantic_embedding_usage_summary(%s)",
                (organization_id,),
            )
            embedding_usage = cursor.fetchone()
            cursor.execute(
                """SELECT COUNT(*) FROM vc_jobs
                   WHERE organization_id=%s AND status='awaiting_review'
                     AND failure_code='provider_outcome_uncertain'""",
                (organization_id,),
            )
            pending_provider_reviews = cursor.fetchone()
            cursor.execute(
                """SELECT
                     COALESCE((SELECT SUM(byte_size) FROM vc_artifacts WHERE organization_id=%s),0)
                       + COALESCE((SELECT SUM(byte_size) FROM vc_organization_exports
                                   WHERE organization_id=%s AND expires_at > now()),0),
                     COALESCE((SELECT SUM(byte_size) FROM vc_storage_reservations
                               WHERE organization_id=%s AND status='reserved'),0),
                     COALESCE((SELECT storage_limit_bytes FROM vc_organization_budgets
                               WHERE organization_id=%s),0),
                     now()""",
                (organization_id, organization_id, organization_id, organization_id),
            )
            storage = cursor.fetchone()
    return {
        "generated_at": storage[3],
        "queue": {
            "queued": int(queue[0] or 0),
            "running": int(queue[1] or 0),
            "awaiting_review": int(queue[2] or 0),
            "failed_last_7d": int(queue[3] or 0),
            "oldest_queued_seconds": max(0, int(queue[4] or 0)),
        },
        "provider_usage_30d": {
            "settled_usd": float((usage[0] or 0) + (embedding_usage[0] or 0)),
        },
        "provider_usage_outstanding": {
            "reserved_usd": float((usage[1] or 0) + (embedding_usage[1] or 0)),
        },
        "provider_reviews_pending": int(pending_provider_reviews[0] or 0),
        "storage": {
            "used_bytes": int(storage[0] or 0),
            "reserved_bytes": int(storage[1] or 0),
            "limit_bytes": int(storage[2] or 0),
        },
    }

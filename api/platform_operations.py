"""Read-only, operator-only platform summaries for the offline dashboard command."""
from __future__ import annotations

from typing import Any


MAX_ORGANIZATION_ROWS = 20


def platform_operations_overview(connection: Any) -> dict[str, Any]:
    """Collect bounded cross-organization health metrics using an operator connection.

    This function must only receive a dedicated operator connection. The API's
    tenant runtime role deliberately has no direct access to platform tables.
    """
    privilege = connection.execute(
        "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user"
    ).fetchone()
    if not privilege or not privilege[0]:
        raise PermissionError("Platform operations reporting requires a dedicated BYPASSRLS operator connection")

    budget = connection.execute(
        """SELECT daily_limit_usd, monthly_limit_usd, spending_enabled, updated_at
           FROM vc_platform_budget WHERE id=1"""
    ).fetchone()
    if not budget:
        raise RuntimeError("Platform budget configuration is missing")

    queue = connection.execute(
        """SELECT
             COUNT(*) FILTER (WHERE status='queued'),
             COUNT(*) FILTER (WHERE status='running'),
             COUNT(*) FILTER (WHERE status='awaiting_review'),
             COUNT(*) FILTER (WHERE status='failed' AND completed_at >= now()-interval '7 days'),
             COALESCE(EXTRACT(EPOCH FROM (now()-(MIN(created_at) FILTER (WHERE status='queued')))),0)::bigint,
             COUNT(*) FILTER (WHERE status='running' AND lease_expires_at <= now())
           FROM vc_jobs"""
    ).fetchone()
    decisions = connection.execute(
        """SELECT COUNT(*) FROM vc_jobs
           WHERE status='awaiting_review' AND failure_code='provider_outcome_uncertain'"""
    ).fetchone()[0]

    evaluation_usage = connection.execute(
        """SELECT
             COALESCE(SUM(COALESCE(settled_usd,estimated_usd)) FILTER (
               WHERE reserved_at >= date_trunc('day',now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'),0),
             COALESCE(SUM(COALESCE(settled_usd,estimated_usd)) FILTER (
               WHERE reserved_at >= date_trunc('month',now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'),0),
             COALESCE(SUM(COALESCE(settled_usd,estimated_usd)) FILTER (
               WHERE reserved_at >= now()-interval '30 days'),0),
             COALESCE(SUM(estimated_usd) FILTER (WHERE settled_at IS NULL),0)
           FROM vc_platform_usage_reservations"""
    ).fetchone()
    embedding_usage = connection.execute(
        """SELECT
             COALESCE(SUM(COALESCE(settled_usd,estimated_usd)) FILTER (
               WHERE reserved_at >= date_trunc('day',now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'),0),
             COALESCE(SUM(COALESCE(settled_usd,estimated_usd)) FILTER (
               WHERE reserved_at >= date_trunc('month',now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'),0),
             COALESCE(SUM(COALESCE(settled_usd,estimated_usd)) FILTER (
               WHERE reserved_at >= now()-interval '30 days'),0),
             COALESCE(SUM(estimated_usd) FILTER (WHERE settled_at IS NULL),0)
           FROM vc_semantic_embedding_reservations"""
    ).fetchone()

    storage = connection.execute(
        """SELECT
             (SELECT COUNT(*) FROM vc_organizations WHERE deletion_status='active'),
             (SELECT COUNT(*) FROM vc_organizations WHERE deletion_status='pending'),
             (SELECT COALESCE(SUM(byte_size),0) FROM vc_artifacts),
             (SELECT COALESCE(SUM(byte_size),0) FROM vc_organization_exports WHERE expires_at > now()),
             (SELECT COALESCE(SUM(byte_size),0) FROM vc_storage_reservations WHERE status='reserved')"""
    ).fetchone()
    notifications = connection.execute(
        """SELECT
             COUNT(*) FILTER (WHERE status='queued'),
             COUNT(*) FILTER (WHERE status='delivering'),
             COUNT(*) FILTER (WHERE status='failed'),
             COALESCE(EXTRACT(EPOCH FROM (now()-(MIN(created_at) FILTER (WHERE status='queued')))),0)::bigint
           FROM vc_notification_outbox"""
    ).fetchone()
    organizations = connection.execute(
        """WITH evaluation_usage AS (
             SELECT organization_id,
                    SUM(COALESCE(settled_usd,estimated_usd)) FILTER (WHERE reserved_at >= now()-interval '30 days') AS recent_usd,
                    SUM(estimated_usd) FILTER (WHERE settled_at IS NULL) AS reserved_usd
             FROM vc_platform_usage_reservations GROUP BY organization_id
           ), embedding_usage AS (
             SELECT organization_id,
                    SUM(COALESCE(settled_usd,estimated_usd)) FILTER (WHERE reserved_at >= now()-interval '30 days') AS recent_usd,
                    SUM(estimated_usd) FILTER (WHERE settled_at IS NULL) AS reserved_usd
             FROM vc_semantic_embedding_reservations GROUP BY organization_id
           )
           SELECT organization.id, organization.name,
                  COALESCE(evaluation_usage.recent_usd,0)+COALESCE(embedding_usage.recent_usd,0),
                  COALESCE(evaluation_usage.reserved_usd,0)+COALESCE(embedding_usage.reserved_usd,0)
           FROM vc_organizations AS organization
           LEFT JOIN evaluation_usage ON evaluation_usage.organization_id=organization.id
           LEFT JOIN embedding_usage ON embedding_usage.organization_id=organization.id
           ORDER BY COALESCE(evaluation_usage.reserved_usd,0)+COALESCE(embedding_usage.reserved_usd,0) DESC,
                    COALESCE(evaluation_usage.recent_usd,0)+COALESCE(embedding_usage.recent_usd,0) DESC,
                    organization.id
           LIMIT %s""",
        (MAX_ORGANIZATION_ROWS,),
    ).fetchall()

    return {
        "platform_budget": {
            "daily_limit_usd": float(budget[0]),
            "monthly_limit_usd": float(budget[1]),
            "spending_enabled": bool(budget[2]),
            "updated_at": budget[3],
        },
        "queue": {
            "queued": int(queue[0] or 0),
            "running": int(queue[1] or 0),
            "awaiting_review": int(queue[2] or 0),
            "failed_last_7d": int(queue[3] or 0),
            "oldest_queued_seconds": max(0, int(queue[4] or 0)),
            "expired_leases": int(queue[5] or 0),
            "provider_decisions_pending": int(decisions or 0),
        },
        "provider_usage": {
            "today_usd": float((evaluation_usage[0] or 0) + (embedding_usage[0] or 0)),
            "month_usd": float((evaluation_usage[1] or 0) + (embedding_usage[1] or 0)),
            "last_30_days_usd": float((evaluation_usage[2] or 0) + (embedding_usage[2] or 0)),
            "outstanding_reservations_usd": float((evaluation_usage[3] or 0) + (embedding_usage[3] or 0)),
        },
        "notifications": {
            "queued": int(notifications[0] or 0),
            "delivering": int(notifications[1] or 0),
            "failed": int(notifications[2] or 0),
            "oldest_queued_seconds": max(0, int(notifications[3] or 0)),
        },
        "storage": {
            "active_organizations": int(storage[0] or 0),
            "deletion_pending_organizations": int(storage[1] or 0),
            "artifact_bytes": int(storage[2] or 0),
            "unexpired_export_bytes": int(storage[3] or 0),
            "reserved_bytes": int(storage[4] or 0),
        },
        "highest_usage_organizations": [
            {
                "organization_id": row[0],
                "name": row[1],
                "last_30_days_usd": float(row[2] or 0),
                "outstanding_reservations_usd": float(row[3] or 0),
            }
            for row in organizations
        ],
        "organization_rows_limited_to": MAX_ORGANIZATION_ROWS,
    }

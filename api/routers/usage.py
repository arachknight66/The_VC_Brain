"""/api/v1/usage: what a workspace has used, and the allowance every workspace shares."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from api.database import DatabaseUnavailable
from api.deps import _identity, tenant_connection

router = APIRouter()


@router.get("/usage")
def get_workspace_usage(request: Request) -> dict:
    """Return the workspace's limits, what it has used, and when the monthly counts restart."""
    identity = _identity(request)
    organization_id = identity.organization_id
    try:
        with tenant_connection(organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT plan.seat_limit, plan.monthly_ai_cap_usd, plan.daily_ai_cap_usd,
                              plan.storage_cap_bytes, plan.monthly_evaluations_limit,
                              (date_trunc('month', now() AT TIME ZONE 'UTC') + interval '1 month') AT TIME ZONE 'UTC'
                       FROM vc_plan_limits(%s) AS plan""",
                    (organization_id,),
                )
                seats, monthly_ai, daily_ai, storage, evaluations, resets_at = cursor.fetchone()
                cursor.execute(
                    """SELECT
                         (SELECT COUNT(*) FROM vc_memberships
                           WHERE organization_id = %(org)s AND revoked_at IS NULL),
                         (SELECT COUNT(*) FROM vc_invitations
                           WHERE organization_id = %(org)s AND accepted_at IS NULL
                             AND revoked_at IS NULL AND expires_at > now()),
                         (SELECT COUNT(*) FROM vc_evaluations
                           WHERE organization_id = %(org)s
                             AND created_at >= date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'),
                         (SELECT COALESCE(SUM(byte_size), 0) FROM vc_artifacts
                           WHERE organization_id = %(org)s),
                         vc_ai_spend_this_month(%(org)s)""",
                    {"org": organization_id},
                )
                members, invitations, evaluations_used, storage_used, ai_spend = cursor.fetchone()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        "limits": {
            "seats": seats,
            "evaluations_per_month": evaluations,
            "ai_usd_per_month": float(monthly_ai),
            "ai_usd_per_day": float(daily_ai),
            "storage_bytes": int(storage),
        },
        "usage": {
            "active_seats": int(members),
            "pending_invitations": int(invitations),
            "evaluations_this_month": int(evaluations_used),
            "storage_used_bytes": int(storage_used),
            "ai_spend_month_usd": round(float(ai_spend), 4),
        },
        "resets_at": resets_at.isoformat(),
    }

"""/api/v1 subscription plans, tenant entitlements, and payment-free upgrade requests."""
from __future__ import annotations

import hashlib
import json
import os
import uuid

from fastapi import APIRouter, Header, HTTPException, Request

from api.billing_adapter import (
    BillingDisabledError,
    WebhookSignatureError,
    create_checkout_session,
    create_portal_session,
    stripe_billing_enabled,
    verify_stripe_webhook_signature,
)
from api.database import DatabaseUnavailable
from api.deps import _identity, _require_admin, tenant_connection
from api.schemas.v1 import CheckoutSessionRequest, SubscriptionUpgradeRequestCreate

router = APIRouter()

DEFAULT_PLAN_CATALOG: list[dict] = [
    {
        "code": "free",
        "display_name": "Free",
        "tagline": "For solo angels and scouts exploring evidence-backed diligence",
        "monthly_price_usd": 0,
        "seat_limit": 1,
        "monthly_ai_cap_usd": 2.0,
        "daily_ai_cap_usd": 1.0,
        "storage_cap_bytes": 26_214_400,
        "monthly_evaluations_limit": 10,
        "feature_flags": {
            "lexical_search": True,
            "semantic_search": False,
            "investor_chat": False,
            "nl_search": False,
            "slack_alerts": False,
            "org_exports": False,
            "sso_saml": False,
        },
    },
    {
        "code": "pro",
        "display_name": "Pro",
        "tagline": "For active solo investors running weekly sourcing and deep dives",
        "monthly_price_usd": 29,
        "seat_limit": 1,
        "monthly_ai_cap_usd": 25.0,
        "daily_ai_cap_usd": 5.0,
        "storage_cap_bytes": 262_144_000,
        "monthly_evaluations_limit": 100,
        "feature_flags": {
            "lexical_search": True,
            "semantic_search": True,
            "investor_chat": True,
            "nl_search": True,
            "slack_alerts": False,
            "org_exports": True,
            "sso_saml": False,
        },
    },
    {
        "code": "team",
        "display_name": "Team",
        "tagline": "For seed and boutique funds collaborating across sourcing, diligence, and IC",
        "monthly_price_usd": 99,
        "seat_limit": 10,
        "monthly_ai_cap_usd": 150.0,
        "daily_ai_cap_usd": 25.0,
        "storage_cap_bytes": 1_073_741_824,
        "monthly_evaluations_limit": 500,
        "feature_flags": {
            "lexical_search": True,
            "semantic_search": True,
            "investor_chat": True,
            "nl_search": True,
            "slack_alerts": True,
            "org_exports": True,
            "sso_saml": False,
        },
    },
    {
        "code": "enterprise",
        "display_name": "Enterprise",
        "tagline": "For institutional funds and corporate VC arms with custom governance",
        "monthly_price_usd": None,
        "seat_limit": None,
        "monthly_ai_cap_usd": 1000.0,
        "daily_ai_cap_usd": 150.0,
        "storage_cap_bytes": 10_737_418_240,
        "monthly_evaluations_limit": None,
        "feature_flags": {
            "lexical_search": True,
            "semantic_search": True,
            "investor_chat": True,
            "nl_search": True,
            "slack_alerts": True,
            "org_exports": True,
            "sso_saml": True,
        },
    },
]


@router.get("/subscription")
def get_organization_subscription(request: Request) -> dict:
    """Return the active organization's subscription tier, live usage, and plan catalog."""
    identity = _identity(request)
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT code, display_name, tagline, monthly_price_usd, seat_limit,
                              monthly_ai_cap_usd, daily_ai_cap_usd, storage_cap_bytes,
                              monthly_evaluations_limit, feature_flags
                       FROM vc_subscription_plans
                       ORDER BY sort_order ASC, code ASC"""
                )
                plan_rows = cursor.fetchall()
                plans = [
                    {
                        "code": r[0],
                        "display_name": r[1],
                        "tagline": r[2],
                        "monthly_price_usd": r[3],
                        "seat_limit": r[4],
                        "monthly_ai_cap_usd": float(r[5]),
                        "daily_ai_cap_usd": float(r[6]),
                        "storage_cap_bytes": int(r[7]),
                        "monthly_evaluations_limit": r[8],
                        "feature_flags": r[9] or {},
                    }
                    for r in plan_rows
                ] or DEFAULT_PLAN_CATALOG

                cursor.execute(
                    """SELECT s.plan_code, s.status, s.seat_limit, s.monthly_ai_cap_usd,
                              s.daily_ai_cap_usd, s.storage_cap_bytes, s.monthly_evaluations_limit,
                              s.feature_flags, s.updated_at
                       FROM vc_organization_subscriptions AS s
                       WHERE s.organization_id = %s
                       LIMIT 1""",
                    (identity.organization_id,),
                )
                sub = cursor.fetchone()

                cursor.execute(
                    """SELECT COUNT(*) FROM vc_memberships
                       WHERE organization_id = %s AND revoked_at IS NULL""",
                    (identity.organization_id,),
                )
                active_seats = int(cursor.fetchone()[0])

                cursor.execute(
                    """SELECT COUNT(*) FROM vc_invitations
                       WHERE organization_id = %s
                         AND accepted_at IS NULL
                         AND revoked_at IS NULL
                         AND expires_at > now()""",
                    (identity.organization_id,),
                )
                pending_invitations = int(cursor.fetchone()[0])

                cursor.execute(
                    """SELECT COUNT(*) FROM vc_evaluations
                       WHERE organization_id = %s
                         AND created_at >= date_trunc('month', now())""",
                    (identity.organization_id,),
                )
                evaluations_this_month = int(cursor.fetchone()[0])

                cursor.execute(
                    """SELECT COALESCE(SUM(byte_size), 0) FROM vc_artifacts
                       WHERE organization_id = %s""",
                    (identity.organization_id,),
                )
                storage_used_bytes = int(cursor.fetchone()[0])

                cursor.execute(
                    """SELECT COALESCE(SUM(COALESCE(actual_usd, reserved_usd)), 0)
                       FROM vc_usage_reservations
                       WHERE organization_id = %s
                         AND status IN ('reserved', 'settled', 'uncertain')
                         AND created_at >= date_trunc('month', now())""",
                    (identity.organization_id,),
                )
                ai_spend_month_usd = float(cursor.fetchone()[0])

                cursor.execute(
                    """SELECT id, current_plan_code, requested_plan_code, team_size_estimate,
                              note, status, created_at
                       FROM vc_subscription_upgrade_requests
                       WHERE organization_id = %s
                       ORDER BY created_at DESC
                       LIMIT 10""",
                    (identity.organization_id,),
                )
                upgrade_requests = [
                    {
                        "request_id": row[0],
                        "current_plan_code": row[1],
                        "requested_plan_code": row[2],
                        "team_size_estimate": row[3],
                        "note": row[4],
                        "status": row[5],
                        "created_at": row[6].isoformat() if hasattr(row[6], "isoformat") else str(row[6]),
                    }
                    for row in cursor.fetchall()
                ]
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    fallback = plans[0]
    current = (
        {
            "plan_code": sub[0],
            "status": sub[1],
            "seat_limit": sub[2],
            "monthly_ai_cap_usd": float(sub[3]),
            "daily_ai_cap_usd": float(sub[4]),
            "storage_cap_bytes": int(sub[5]),
            "monthly_evaluations_limit": sub[6],
            "feature_flags": sub[7] or {},
            "updated_at": sub[8].isoformat() if hasattr(sub[8], "isoformat") else str(sub[8]),
        }
        if sub
        else {
            "plan_code": fallback["code"],
            "status": "active",
            "seat_limit": fallback["seat_limit"],
            "monthly_ai_cap_usd": fallback["monthly_ai_cap_usd"],
            "daily_ai_cap_usd": fallback["daily_ai_cap_usd"],
            "storage_cap_bytes": fallback["storage_cap_bytes"],
            "monthly_evaluations_limit": fallback["monthly_evaluations_limit"],
            "feature_flags": fallback["feature_flags"],
            "updated_at": None,
        }
    )

    live_billing = stripe_billing_enabled()
    return {
        "billing_status": "stripe_enabled" if live_billing else "payments_coming_soon",
        "billing_notice": (
            "Self-serve Stripe billing is enabled for this deployment."
            if live_billing
            else "Payments are not enabled yet. You are on a preview plan with no card on file."
        ),
        "subscription": current,
        "usage": {
            "active_seats": active_seats,
            "pending_invitations": pending_invitations,
            "evaluations_this_month": evaluations_this_month,
            "storage_used_bytes": storage_used_bytes,
            "ai_spend_month_usd": round(ai_spend_month_usd, 4),
        },
        "plans": plans,
        "upgrade_requests": upgrade_requests,
    }


@router.post("/subscription/upgrade-request", status_code=201)
def create_subscription_upgrade_request(
    payload: SubscriptionUpgradeRequestCreate,
    request: Request,
) -> dict:
    """Record an administrator's plan-upgrade request (no payment collected yet)."""
    _require_admin(request)
    identity = _identity(request)
    request_id = f"subreq_{uuid.uuid4().hex[:16]}"
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT plan_code FROM vc_organization_subscriptions
                       WHERE organization_id = %s LIMIT 1""",
                    (identity.organization_id,),
                )
                row = cursor.fetchone()
                current_plan_code = row[0] if row else "free"
                if current_plan_code == payload.requested_plan_code:
                    raise HTTPException(
                        status_code=409,
                        detail=f"This workspace is already on the {current_plan_code} plan.",
                    )
                cursor.execute(
                    """INSERT INTO vc_subscription_upgrade_requests (
                           id, organization_id, requested_by, current_plan_code,
                           requested_plan_code, team_size_estimate, note
                       ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                       RETURNING created_at""",
                    (
                        request_id,
                        identity.organization_id,
                        identity.user_id,
                        current_plan_code,
                        payload.requested_plan_code,
                        payload.team_size_estimate,
                        payload.note,
                    ),
                )
                created_at = cursor.fetchone()[0]
                cursor.execute(
                    """INSERT INTO vc_audit_events (id, organization_id, actor_user_id, action, metadata)
                       VALUES (%s, %s, %s, 'requested subscription upgrade', %s::jsonb)""",
                    (
                        uuid.uuid4().hex,
                        identity.organization_id,
                        identity.user_id,
                        json.dumps({
                            "request_id": request_id,
                            "current_plan_code": current_plan_code,
                            "requested_plan_code": payload.requested_plan_code,
                            "team_size_estimate": payload.team_size_estimate,
                        }),
                    ),
                )
    except HTTPException:
        raise
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {
        "request": {
            "request_id": request_id,
            "current_plan_code": current_plan_code,
            "requested_plan_code": payload.requested_plan_code,
            "team_size_estimate": payload.team_size_estimate,
            "note": payload.note,
            "status": "pending",
            "created_at": created_at.isoformat() if hasattr(created_at, "isoformat") else str(created_at),
        },
        "billing_status": "payments_coming_soon",
        "message": "Upgrade request recorded. No payment has been collected.",
    }


@router.post("/subscription/checkout")
def start_subscription_checkout(payload: CheckoutSessionRequest, request: Request) -> dict:
    """Create a Stripe Checkout session when live billing is explicitly enabled."""
    _require_admin(request)
    identity = _identity(request)
    base_url = (os.getenv("VC_BRAIN_WEB_BASE_URL", "").strip() or "http://localhost:3000").rstrip("/")
    try:
        return create_checkout_session(
            organization_id=identity.organization_id,
            customer_email=identity.email,
            plan_code=payload.plan_code,
            success_url=f"{base_url}/?organizationId={identity.organization_id}&billing=success",
            cancel_url=f"{base_url}/?organizationId={identity.organization_id}&billing=cancelled",
        )
    except BillingDisabledError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/subscription/portal")
def start_subscription_portal(request: Request) -> dict:
    """Create a Stripe Customer Portal session when live billing is enabled."""
    _require_admin(request)
    identity = _identity(request)
    if not stripe_billing_enabled():
        raise HTTPException(status_code=503, detail="Payments are not enabled yet in this deployment.")
    try:
        with tenant_connection(identity.organization_id, identity.user_id) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT external_customer_id FROM vc_organization_subscriptions WHERE organization_id = %s LIMIT 1",
                    (identity.organization_id,),
                )
                row = cursor.fetchone()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not row or not row[0]:
        raise HTTPException(status_code=404, detail="No external billing customer is attached to this workspace yet.")
    base_url = (os.getenv("VC_BRAIN_WEB_BASE_URL", "").strip() or "http://localhost:3000").rstrip("/")
    try:
        return create_portal_session(customer_id=row[0], return_url=f"{base_url}/?organizationId={identity.organization_id}")
    except BillingDisabledError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/webhooks/stripe")
async def stripe_webhook(
    request: Request,
    stripe_signature: str | None = Header(default=None, alias="Stripe-Signature"),
) -> dict:
    """Verify and idempotently apply signed Stripe subscription webhooks (opt-in)."""
    if not stripe_billing_enabled():
        raise HTTPException(status_code=503, detail="Stripe webhook ingestion is disabled.")
    raw = await request.body()
    try:
        verify_stripe_webhook_signature(raw, stripe_signature or "")
    except WebhookSignatureError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        event = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Malformed webhook JSON") from exc

    event_id = str(event.get("id") or "")
    event_type = str(event.get("type") or "")
    obj = (event.get("data") or {}).get("object") or {}
    metadata = obj.get("metadata") or {}
    org_id = metadata.get("organization_id") or obj.get("client_reference_id")
    plan_code = metadata.get("plan_code")
    if event_type == "customer.subscription.deleted":
        plan_code = "free"
    status_value = "active" if event_type != "customer.subscription.deleted" else "active"
    customer_id = obj.get("customer")
    subscription_id = obj.get("subscription") or (obj.get("id") if event_type.startswith("customer.subscription.") else None)
    digest = hashlib.sha256(raw).hexdigest()

    try:
        with tenant_connection("billing-webhook", "stripe-webhook") as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT vc_apply_subscription_billing_event(%s, %s, %s, %s, %s, %s, %s, %s)",
                    (event_id, event_type, org_id, plan_code, status_value, customer_id, subscription_id, digest),
                )
                applied = bool(cursor.fetchone()[0])
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {"received": True, "event_id": event_id, "applied": applied}

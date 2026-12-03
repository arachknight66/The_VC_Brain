"""Opt-in Stripe Billing adapter (strictly disabled until explicitly enabled).

Payments remain OFF by default (``VC_BRAIN_STRIPE_ENABLED=false``). When enabled
by an operator in Phase 6 Commercial GA, this module verifies Stripe webhook
signatures using constant-time HMAC-SHA256 and creates Checkout / Customer Portal
sessions via Stripe's HTTPS API without adding external SDK bloat.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import time
from typing import Any

import httpx


class BillingDisabledError(RuntimeError):
    """Stripe billing is intentionally disabled in this deployment."""


class WebhookSignatureError(ValueError):
    """Stripe webhook signature is missing, malformed, stale, or invalid."""


def stripe_billing_enabled() -> bool:
    return (
        os.getenv("VC_BRAIN_STRIPE_ENABLED", "false").strip().lower() == "true"
        and bool(os.getenv("STRIPE_SECRET_KEY", "").strip())
        and bool(os.getenv("STRIPE_WEBHOOK_SECRET", "").strip())
    )


def price_id_for_plan(plan_code: str) -> str | None:
    mapping = {
        "pro": os.getenv("STRIPE_PRICE_ID_PRO", "").strip(),
        "team": os.getenv("STRIPE_PRICE_ID_TEAM", "").strip(),
    }
    return mapping.get(plan_code) or None


def verify_stripe_webhook_signature(
    payload_bytes: bytes,
    signature_header: str,
    *,
    secret: str | None = None,
    tolerance_seconds: int = 300,
    now: int | None = None,
) -> None:
    """Verify Stripe's ``t=...,v1=...`` webhook HMAC-SHA256 signature."""
    signing_secret = (secret if secret is not None else os.getenv("STRIPE_WEBHOOK_SECRET", "")).strip()
    if not signing_secret:
        raise WebhookSignatureError("Stripe webhook secret is not configured")
    if not signature_header:
        raise WebhookSignatureError("Missing Stripe-Signature header")

    timestamp: int | None = None
    signatures: list[str] = []
    for part in signature_header.split(","):
        key, _, value = part.strip().partition("=")
        if key == "t" and value.isdigit():
            timestamp = int(value)
        elif key == "v1" and value:
            signatures.append(value)

    if timestamp is None or not signatures:
        raise WebhookSignatureError("Malformed Stripe-Signature header")

    current_time = int(time.time()) if now is None else int(now)
    if abs(current_time - timestamp) > tolerance_seconds:
        raise WebhookSignatureError("Stripe webhook timestamp is outside tolerance window")

    signed_payload = f"{timestamp}.".encode("ascii") + payload_bytes
    expected = hmac.new(signing_secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, sig) for sig in signatures):
        raise WebhookSignatureError("Invalid Stripe webhook signature")


def create_checkout_session(
    *,
    organization_id: str,
    customer_email: str,
    plan_code: str,
    success_url: str,
    cancel_url: str,
) -> dict[str, Any]:
    if not stripe_billing_enabled():
        raise BillingDisabledError("Payments are not enabled yet in this deployment.")
    price_id = price_id_for_plan(plan_code)
    if not price_id:
        raise BillingDisabledError(f"Stripe price ID for plan '{plan_code}' is not configured.")

    response = httpx.post(
        "https://api.stripe.com/v1/checkout/sessions",
        headers={"Authorization": f"Bearer {os.environ['STRIPE_SECRET_KEY'].strip()}"},
        data={
            "mode": "subscription",
            "customer_email": customer_email,
            "client_reference_id": organization_id,
            "success_url": success_url,
            "cancel_url": cancel_url,
            "line_items[0][price]": price_id,
            "line_items[0][quantity]": "1",
            "metadata[organization_id]": organization_id,
            "metadata[plan_code]": plan_code,
        },
        timeout=15.0,
    )
    response.raise_for_status()
    data = response.json()
    return {"session_id": data["id"], "checkout_url": data["url"]}


def create_portal_session(*, customer_id: str, return_url: str) -> dict[str, Any]:
    if not stripe_billing_enabled():
        raise BillingDisabledError("Payments are not enabled yet in this deployment.")
    response = httpx.post(
        "https://api.stripe.com/v1/billing_portal/sessions",
        headers={"Authorization": f"Bearer {os.environ['STRIPE_SECRET_KEY'].strip()}"},
        data={"customer": customer_id, "return_url": return_url},
        timeout=15.0,
    )
    response.raise_for_status()
    data = response.json()
    return {"portal_url": data["url"]}

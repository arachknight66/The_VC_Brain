"""Transactional email delivery for magic links and auth verification.

Uses Resend HTTPS API when ``RESEND_API_KEY`` and ``VC_BRAIN_EMAIL_FROM`` are
configured. In local development without email credentials, logs a redacted
status message and returns ``delivery_mode="dev_preview"`` so local flows remain
testable without leaking links in production.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass

import httpx

logger = logging.getLogger("vc_brain.email")


@dataclass(frozen=True)
class EmailDeliveryResult:
    delivered: bool
    delivery_mode: str
    preview_url: str | None = None


def send_magic_link_email(*, to_email: str, sign_in_url: str) -> EmailDeliveryResult:
    api_key = os.getenv("RESEND_API_KEY", "").strip()
    sender = os.getenv("VC_BRAIN_EMAIL_FROM", "").strip()
    if api_key and sender:
        response = httpx.post(
            "https://api.resend.com/emails",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "from": sender,
                "to": [to_email],
                "subject": "Sign in to The VC Brain",
                "text": (
                    "Use this one-time link to sign in to The VC Brain. "
                    f"It expires in 15 minutes:\n\n{sign_in_url}\n\n"
                    "If you did not request this link, you can safely ignore this email."
                ),
            },
            timeout=10.0,
        )
        response.raise_for_status()
        return EmailDeliveryResult(delivered=True, delivery_mode="resend")

    is_prod = os.getenv("NODE_ENV", "").strip().lower() == "production"
    if is_prod:
        logger.warning("Transactional email provider is not configured in production")
        return EmailDeliveryResult(delivered=False, delivery_mode="unconfigured")

    logger.info("Magic link generated in local development mode for %s", to_email)
    return EmailDeliveryResult(delivered=True, delivery_mode="dev_preview", preview_url=sign_in_url)

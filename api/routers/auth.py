"""/api/v1 authentication routes (email/password, magic links, OAuth account linking).

These routes are called exclusively by the Next.js server-side BFF using a
short-lived HS256 assertion signed with ``VC_BRAIN_INTERNAL_JWT_SECRET``.
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request

from api.database import DatabaseUnavailable
from api.deps import _identity, tenant_connection
from api.schemas.v1 import (
    EmailLoginRequest,
    EmailRegisterRequest,
    MagicLinkRequest,
    MagicLinkVerifyRequest,
    OAuthResolveRequest,
    RegistrationConfirmRequest,
)
from utils.email_client import send_magic_link_email, send_registration_email
from utils.password_auth import (
    generate_email_token,
    hash_email_token,
    hash_password,
    verify_password,
)

router = APIRouter()

MAGIC_LINK_TTL_MINUTES = 15


def _web_base_url() -> str:
    return (os.getenv("VC_BRAIN_WEB_BASE_URL", "").strip() or "http://localhost:3000").rstrip("/")


def _safe_return_path(value: str) -> str:
    return value if value.startswith("/") and not value.startswith("//") else "/"


def _user_payload(row, provider: str) -> dict:
    return {
        "user_id": row[0],
        "email": row[1],
        "display_name": row[2],
        "full_name": row[2],
        "provider": provider,
    }


def _limit_from_env(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, "") or default))
    except ValueError:
        return default


def _require_email_allowance(cursor, email: str) -> None:
    """Stop one address, or the whole site, from being used to send mail in bulk.

    Call this in the transaction that creates the token. The answer is the same
    whether or not the address has an account.
    """
    cursor.execute(
        "SELECT vc_auth_email_allowance(%s, %s, %s)",
        (
            email,
            _limit_from_env("VC_BRAIN_AUTH_EMAILS_PER_ADDRESS_PER_HOUR", 5),
            # Resend's free plan stops at 100 emails in a UTC day.
            _limit_from_env("VC_BRAIN_AUTH_EMAILS_PER_DAY", 90),
        ),
    )
    verdict = cursor.fetchone()[0]
    if verdict == "address_limit":
        raise HTTPException(
            status_code=429,
            detail="We have sent several emails to this address in the last hour. Open the newest one, or try again later.",
            headers={"Retry-After": "3600"},
        )
    if verdict != "allowed":
        raise HTTPException(
            status_code=429,
            detail="We have reached today’s limit for sign-in emails. Use Google to sign in, or try again tomorrow.",
            headers={"Retry-After": "3600"},
        )


def _start_email_confirmation(
    *,
    email: str,
    display_name: str,
    return_to: str,
    password_hash: str | None = None,
    provider: str | None = None,
    provider_subject: str | None = None,
) -> dict:
    """Hold a password or external identity until the mailbox owner confirms it.

    ``binding`` goes to the browser that asked, never into the email. Both halves
    are needed to apply the pending request.
    """
    raw_token, token_hash = generate_email_token()
    raw_binding, binding_hash = generate_email_token()
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=MAGIC_LINK_TTL_MINUTES)
    try:
        with tenant_connection("auth-context", f"user:{email}") as connection:
            with connection.cursor() as cursor:
                _require_email_allowance(cursor, email)
                cursor.execute(
                    "SELECT vc_create_registration_token(%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        f"tok_{uuid.uuid4().hex}", email, token_hash, binding_hash, password_hash,
                        display_name, provider, provider_subject, expires_at,
                    ),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail="Authentication service unavailable") from exc

    confirm_url = (
        f"{_web_base_url()}/api/auth/email/confirm?"
        f"{urlencode({'token': raw_token, 'return_to': _safe_return_path(return_to)})}"
    )
    try:
        delivery = send_registration_email(to_email=email, confirm_url=confirm_url)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail="Confirmation email could not be delivered right now") from exc

    response: dict[str, object] = {
        "status": "confirmation_required" if delivery.delivered else "unconfigured",
        "delivery_mode": delivery.delivery_mode,
        "expires_in_minutes": MAGIC_LINK_TTL_MINUTES,
        "binding": raw_binding,
    }
    if delivery.preview_url:
        response["preview_url"] = delivery.preview_url
    return response


@router.post("/auth/register", status_code=202)
def register_email_account(payload: EmailRegisterRequest, request: Request) -> dict:
    """Start registration. The password takes effect only after email confirmation.

    The response is the same whether or not the address already has an account.
    """
    _identity(request)
    try:
        password_hash = hash_password(payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _start_email_confirmation(
        email=payload.email,
        display_name=payload.display_name,
        return_to=payload.return_to,
        password_hash=password_hash,
    )


@router.post("/auth/register/confirm")
def confirm_registration(payload: RegistrationConfirmRequest, request: Request) -> dict:
    """Consume a confirmation link and apply the pending request if the browser matches."""
    _identity(request)
    try:
        with tenant_connection("auth-context", "auth-verify") as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT user_id, email, display_name, registration_applied "
                    "FROM vc_consume_registration_token(%s, %s)",
                    (
                        hash_email_token(payload.token),
                        hash_email_token(payload.binding) if payload.binding else None,
                    ),
                )
                row = cursor.fetchone()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail="Authentication service unavailable") from exc
    if not row:
        raise HTTPException(status_code=400, detail="This confirmation link is invalid or has expired")
    return {"user": _user_payload(row, "email"), "registration_applied": bool(row[3])}


@router.post("/auth/oauth/resolve")
def resolve_oauth_identity(payload: OAuthResolveRequest, request: Request) -> dict:
    """Map a provider's immutable subject to an account, or ask for email confirmation.

    The email in a Microsoft token can be set by any tenant's administrator, so it
    only says where to send the confirmation. It never selects an account by itself.
    """
    _identity(request)
    try:
        with tenant_connection("auth-context", "auth-verify") as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT user_id, email, display_name FROM vc_lookup_oauth_identity(%s, %s)",
                    (payload.provider, payload.provider_subject),
                )
                row = cursor.fetchone()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail="Authentication service unavailable") from exc
    if row:
        return {"status": "linked", "user": _user_payload(row, payload.provider)}
    return _start_email_confirmation(
        email=payload.email,
        display_name=payload.display_name,
        return_to=payload.return_to,
        provider=payload.provider,
        provider_subject=payload.provider_subject,
    )


@router.post("/auth/login")
def login_email_account(payload: EmailLoginRequest, request: Request) -> dict:
    """Authenticate an email + password account with constant-time verification."""
    _identity(request)
    try:
        with tenant_connection("auth-context", f"user:{payload.email}") as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT user_id, email, display_name, password_hash, email_verified_at FROM vc_lookup_user_credential(%s)",
                    (payload.email,),
                )
                row = cursor.fetchone()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail="Authentication service unavailable") from exc

    if not row or not verify_password(payload.password, row[3]) or row[4] is None:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    return {
        "user": {
            "user_id": row[0],
            "email": row[1],
            "display_name": row[2],
            "full_name": row[2],
            "provider": "email",
        }
    }


@router.post("/auth/magic-link/request", status_code=202)
def request_magic_link(payload: MagicLinkRequest, request: Request) -> dict:
    """Create a single-use 15-minute magic sign-in link and dispatch it by email."""
    _identity(request)
    raw_token, token_hash = generate_email_token()
    token_id = f"tok_{uuid.uuid4().hex}"
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=MAGIC_LINK_TTL_MINUTES)

    try:
        with tenant_connection("auth-context", f"user:{payload.email}") as connection:
            with connection.cursor() as cursor:
                _require_email_allowance(cursor, payload.email)
                cursor.execute(
                    "SELECT vc_create_auth_email_token(%s, %s, 'magic_link', %s, %s)",
                    (token_id, payload.email, token_hash, expires_at),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail="Authentication service unavailable") from exc

    safe_return = _safe_return_path(payload.return_to)
    sign_in_url = f"{_web_base_url()}/api/auth/email/verify?{urlencode({'token': raw_token, 'return_to': safe_return})}"
    try:
        delivery = send_magic_link_email(to_email=payload.email, sign_in_url=sign_in_url)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail="Magic-link email could not be delivered right now") from exc

    response: dict[str, object] = {
        "status": "sent" if delivery.delivered else "unconfigured",
        "delivery_mode": delivery.delivery_mode,
        "expires_in_minutes": MAGIC_LINK_TTL_MINUTES,
    }
    if delivery.preview_url:
        response["preview_url"] = delivery.preview_url
    return response


@router.post("/auth/magic-link/verify")
def verify_magic_link(payload: MagicLinkVerifyRequest, request: Request) -> dict:
    """Consume a single-use magic sign-in token and return the verified user."""
    _identity(request)
    token_hash = hash_email_token(payload.token)
    try:
        with tenant_connection("auth-context", "auth-verify") as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT user_id, email, display_name FROM vc_consume_auth_email_token(%s, 'magic_link')",
                    (token_hash,),
                )
                row = cursor.fetchone()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail="Authentication service unavailable") from exc

    if not row:
        raise HTTPException(status_code=400, detail="This sign-in link is invalid or has expired")

    return {
        "user": {
            "user_id": row[0],
            "email": row[1],
            "display_name": row[2],
            "full_name": row[2],
            "provider": "magic_link",
        }
    }

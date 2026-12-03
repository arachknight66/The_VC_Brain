"""/api/v1 authentication routes (email/password and single-use magic links).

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
)
from utils.email_client import send_magic_link_email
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


@router.post("/auth/register", status_code=201)
def register_email_account(payload: EmailRegisterRequest, request: Request) -> dict:
    """Register a new email + password account using scrypt password hashing."""
    _identity(request)
    try:
        password_hash = hash_password(payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        with tenant_connection("auth-context", f"user:{payload.email}") as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT user_id, email, display_name, password_hash FROM vc_lookup_user_credential(%s)",
                    (payload.email,),
                )
                existing = cursor.fetchone()
                if existing and existing[3]:
                    raise HTTPException(
                        status_code=409,
                        detail="An account with this email already exists. Sign in instead.",
                    )
                cursor.execute(
                    "SELECT user_id, email, display_name, email_verified_at FROM vc_upsert_auth_user(%s, %s, %s, false)",
                    (payload.email, payload.display_name, password_hash),
                )
                row = cursor.fetchone()
    except HTTPException:
        raise
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail="Authentication service unavailable") from exc

    return {
        "user": {
            "user_id": row[0],
            "email": row[1],
            "display_name": row[2],
            "full_name": row[2],
            "provider": "email",
        }
    }


@router.post("/auth/login")
def login_email_account(payload: EmailLoginRequest, request: Request) -> dict:
    """Authenticate an email + password account with constant-time verification."""
    _identity(request)
    try:
        with tenant_connection("auth-context", f"user:{payload.email}") as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT user_id, email, display_name, password_hash FROM vc_lookup_user_credential(%s)",
                    (payload.email,),
                )
                row = cursor.fetchone()
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail="Authentication service unavailable") from exc

    if not row or not verify_password(payload.password, row[3]):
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
                cursor.execute(
                    "SELECT vc_create_auth_email_token(%s, %s, 'magic_link', %s, %s)",
                    (token_id, payload.email, token_hash, expires_at),
                )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail="Authentication service unavailable") from exc

    safe_return = payload.return_to if payload.return_to.startswith("/") and not payload.return_to.startswith("//") else "/"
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

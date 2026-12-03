"""Verification for short-lived web-to-API membership assertions.

The assertion proves who the web application authenticated and which
organization membership it selected. API handlers must still check that the
membership is currently active in PostgreSQL before using tenant data.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import time
from dataclasses import dataclass
from typing import Any


ISSUER = "vc-brain-web"
AUDIENCE = "vc-brain-api"
ALLOWED_ROLES = frozenset({"admin", "member", "viewer"})
MAX_LIFETIME_SECONDS = 120
CLOCK_SKEW_SECONDS = 30
_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:@._-]{0,199}$")


class IdentityAssertionError(ValueError):
    """The assertion is malformed, expired, or outside its allowed scope."""


@dataclass(frozen=True)
class IdentityContext:
    user_id: str
    email: str
    organization_id: str
    role: str
    assertion_id: str


def _decode_segment(segment: str) -> bytes:
    if not segment or not re.fullmatch(r"[A-Za-z0-9_-]+", segment):
        raise IdentityAssertionError("Malformed assertion encoding")
    try:
        return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
    except (binascii.Error, ValueError) as exc:
        raise IdentityAssertionError("Malformed assertion encoding") from exc


def _decode_json(segment: str) -> dict[str, Any]:
    try:
        value = json.loads(_decode_segment(segment))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise IdentityAssertionError("Malformed assertion payload") from exc
    if not isinstance(value, dict):
        raise IdentityAssertionError("Assertion claims must be an object")
    return value


def _required_id(claims: dict[str, Any], key: str) -> str:
    value = claims.get(key)
    if not isinstance(value, str) or not _ID_PATTERN.fullmatch(value):
        raise IdentityAssertionError(f"Invalid {key} claim")
    return value


def verify_identity_assertion(
    token: str,
    *,
    secret: str,
    now: int | None = None,
) -> IdentityContext:
    """Verify an HS256 assertion with a strict, short-lived claim contract."""
    if not isinstance(secret, str) or len(secret.encode("utf-8")) < 32:
        raise IdentityAssertionError("Identity assertion secret must be at least 32 bytes")
    parts = token.split(".") if isinstance(token, str) else []
    if len(parts) != 3:
        raise IdentityAssertionError("Malformed identity assertion")
    encoded_header, encoded_claims, encoded_signature = parts
    header = _decode_json(encoded_header)
    claims = _decode_json(encoded_claims)
    if header.get("alg") != "HS256" or header.get("typ") != "JWT":
        raise IdentityAssertionError("Unsupported identity assertion algorithm")

    expected = hmac.new(
        secret.encode("utf-8"),
        f"{encoded_header}.{encoded_claims}".encode("ascii"),
        hashlib.sha256,
    ).digest()
    if not hmac.compare_digest(_decode_segment(encoded_signature), expected):
        raise IdentityAssertionError("Invalid identity assertion signature")

    if claims.get("iss") != ISSUER:
        raise IdentityAssertionError("Invalid identity assertion issuer")
    audience = claims.get("aud")
    if not (audience == AUDIENCE or isinstance(audience, list) and AUDIENCE in audience):
        raise IdentityAssertionError("Invalid identity assertion audience")

    issued_at, expires_at = claims.get("iat"), claims.get("exp")
    if (
        isinstance(issued_at, bool)
        or not isinstance(issued_at, int)
        or isinstance(expires_at, bool)
        or not isinstance(expires_at, int)
    ):
        raise IdentityAssertionError("Invalid identity assertion timestamps")
    current_time = int(time.time()) if now is None else int(now)
    if issued_at > current_time + CLOCK_SKEW_SECONDS or expires_at <= current_time:
        raise IdentityAssertionError("Identity assertion is not currently valid")
    if expires_at <= issued_at or expires_at - issued_at > MAX_LIFETIME_SECONDS:
        raise IdentityAssertionError("Identity assertion lifetime exceeds the limit")

    user_id = _required_id(claims, "sub")
    organization_id = _required_id(claims, "org_id")
    assertion_id = _required_id(claims, "jti")
    email = claims.get("email")
    role = claims.get("role")
    if not isinstance(email, str) or len(email) > 320 or "@" not in email:
        raise IdentityAssertionError("Invalid email claim")
    if role not in ALLOWED_ROLES:
        raise IdentityAssertionError("Invalid membership role")

    return IdentityContext(
        user_id=user_id,
        email=email.strip().lower(),
        organization_id=organization_id,
        role=role,
        assertion_id=assertion_id,
    )

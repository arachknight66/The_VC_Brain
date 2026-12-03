from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

import pytest

from api.identity import IdentityAssertionError, verify_identity_assertion


SECRET = "a-test-only-signing-secret-that-is-at-least-32-bytes"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _token(claims: dict, secret: str = SECRET) -> str:
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64(json.dumps(claims, separators=(",", ":")).encode())
    signing_input = f"{header}.{payload}"
    signature = hmac.new(secret.encode(), signing_input.encode(), hashlib.sha256).digest()
    return f"{signing_input}.{_b64(signature)}"


def _claims(**updates):
    return {
        "iss": "vc-brain-web",
        "aud": "vc-brain-api",
        "sub": "user:partner@example.com",
        "email": "partner@example.com",
        "org_id": "fund:alpha",
        "role": "member",
        "iat": 1_800_000_000,
        "exp": 1_800_000_090,
        "jti": "assertion-123",
        **updates,
    }


def test_identity_assertion_accepts_signed_short_lived_membership():
    context = verify_identity_assertion(_token(_claims()), secret=SECRET, now=1_800_000_010)

    assert context.user_id == "user:partner@example.com"
    assert context.email == "partner@example.com"
    assert context.organization_id == "fund:alpha"
    assert context.role == "member"


def test_identity_assertion_rejects_tampering_and_malformed_tokens():
    token = _token(_claims())
    changed = token.rsplit(".", 1)[0] + "." + _b64(b"wrong-signature")
    for value in (changed, "x.y.z", ""):
        with pytest.raises(IdentityAssertionError):
            verify_identity_assertion(value, secret=SECRET, now=1_800_000_010)


@pytest.mark.parametrize(
    "updates",
    [
        {"exp": 1_800_000_000},
        {"aud": "another-api"},
        {"role": "owner"},
        {"iat": 1_800_000_000, "exp": 1_800_000_121},
        {"iat": 1_800_000_100},
        {"org_id": ""},
    ],
)
def test_identity_assertion_rejects_expired_wrong_scope_or_invalid_claims(updates):
    with pytest.raises(IdentityAssertionError):
        verify_identity_assertion(_token(_claims(**updates)), secret=SECRET, now=1_800_000_010)


def test_identity_assertion_requires_a_strong_secret():
    with pytest.raises(IdentityAssertionError):
        verify_identity_assertion(_token(_claims(), secret="short"), secret="short", now=1_800_000_010)


def test_api_rejects_identity_after_membership_is_revoked(monkeypatch):
    from fastapi.testclient import TestClient
    import api.main as api_main

    monkeypatch.setenv("VC_BRAIN_INTERNAL_JWT_SECRET", SECRET)
    monkeypatch.setattr(api_main, "current_membership", lambda _identity: None)
    now = int(time.time())
    token = _token(_claims(iat=now, exp=now + 90))

    response = TestClient(api_main.app).get(
        "/api/v1/me", headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "Organization membership is no longer active"}


def test_organization_context_endpoint_uses_backend_membership_without_tenant_assertion(monkeypatch):
    from fastapi.testclient import TestClient
    import api.main as api_main
    import api.v1 as versioned_api

    monkeypatch.setenv("VC_BRAIN_INTERNAL_JWT_SECRET", SECRET)
    monkeypatch.setattr(versioned_api, "list_user_organizations", lambda _identity: [
        {"id": "fund:alpha", "name": "Alpha Fund", "deleted_at": None,
         "purge_after": None, "deletion_status": "active", "role": "viewer"},
    ])
    now = int(time.time())
    token = _token(_claims(org_id="organization-context", role="member", iat=now, exp=now + 90))

    response = TestClient(api_main.app).get(
        "/api/v1/organizations",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json()["role"] == "viewer"
    assert response.json()["organization"]["id"] == "fund:alpha"


def test_lifecycle_exception_uses_database_role_instead_of_asserted_role(monkeypatch):
    import asyncio
    from starlette.requests import Request
    import api.main as api_main

    monkeypatch.setenv("VC_BRAIN_INTERNAL_JWT_SECRET", SECRET)
    observed = []
    monkeypatch.setattr(api_main, "current_membership", lambda _identity, **kwargs: observed.append(kwargs) or "admin")
    now = int(time.time())
    token = _token(_claims(role="member", iat=now, exp=now + 90))
    request = Request({
        "type": "http", "method": "DELETE", "path": "/api/v1/organization",
        "headers": [(b"authorization", f"Bearer {token}".encode())],
    })

    async def endpoint(received):
        return received.state.role

    role = asyncio.run(api_main.require_identity_assertion(request, endpoint))

    assert role == "admin"
    assert observed == [{"allow_deletion_pending": True}]


def test_cors_allows_preflight_for_versioned_patch_mutations():
    from api.main import app
    from starlette.middleware.cors import CORSMiddleware

    cors = next(middleware for middleware in app.user_middleware if middleware.cls is CORSMiddleware)
    assert "PATCH" in cors.kwargs["allow_methods"]


@pytest.mark.parametrize(
    "schema_ready, expected_status, expected_body",
    [
        (True, 200, {"status": "ready", "dependency": "postgresql"}),
        (False, 503, {"status": "not_ready", "dependency": "product_schema"}),
    ],
)
def test_readiness_reports_database_and_schema_state(monkeypatch, schema_ready, expected_status, expected_body):
    import api.main as api_main

    class _Cursor:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def execute(self, query):
            assert "vc_artifact_pages" in query and "vc_storage_reservations" in query
        def fetchone(self): return (schema_ready,)

    class _Connection:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def cursor(self): return _Cursor()

    monkeypatch.setattr(api_main, "_connect", lambda: _Connection())
    response = api_main.readiness()
    if hasattr(response, "status_code"):
        assert response.status_code == expected_status
        assert response.body == json.dumps(expected_body, separators=(",", ":")).encode()
    else:
        assert expected_status == 200
        assert response == expected_body


def test_readiness_fails_closed_when_postgres_is_unavailable(monkeypatch):
    import api.main as api_main
    from starlette.responses import JSONResponse

    monkeypatch.setattr(api_main, "_connect", lambda: (_ for _ in ()).throw(RuntimeError("offline")))
    response = api_main.readiness()
    assert isinstance(response, JSONResponse)
    assert response.status_code == 503

"""Tests for Phase 2 multi-provider auth, self-serve org onboarding, and dynamic worker discovery."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import HTTPException

import api.v1 as v1
import api.worker as worker
from api.schemas.v1 import (
    EmailLoginRequest,
    EmailRegisterRequest,
    MagicLinkRequest,
    MagicLinkVerifyRequest,
    OrganizationCreate,
)
from utils.password_auth import generate_email_token, hash_email_token, hash_password, verify_password


def test_scrypt_password_hash_and_verify_roundtrip():
    hashed = hash_password("VentureCapital2026!")
    assert hashed.startswith("scrypt$")
    assert verify_password("VentureCapital2026!", hashed) is True
    assert verify_password("WrongPassword123!", hashed) is False
    assert verify_password("VentureCapital2026!", "invalid-format") is False
    with pytest.raises(ValueError):
        hash_password("short")


def test_email_token_generation_and_hash_stability():
    raw, digest = generate_email_token()
    assert len(raw) >= 32
    assert len(digest) == 64
    assert hash_email_token(raw) == digest


class _FakeCursor:
    def __init__(self, rows_by_call: list[object]):
        self.rows_by_call = list(rows_by_call)
        self.executed: list[tuple[str, tuple]] = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def execute(self, query: str, params=()):
        self.executed.append((query, params))

    def fetchone(self):
        if self.executed and "vc_auth_email_allowance" in self.executed[-1][0]:
            return ("allowed",)
        return self.rows_by_call.pop(0) if self.rows_by_call else None

    def fetchall(self):
        return self.rows_by_call.pop(0) if self.rows_by_call else []


class _FakeConnection:
    def __init__(self, cursor: _FakeCursor):
        self._cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def cursor(self):
        return self._cursor


def _auth_request(email: str = "founder@fund.vc"):
    return SimpleNamespace(
        state=SimpleNamespace(
            identity=SimpleNamespace(
                user_id=f"user:{email}",
                email=email,
                organization_id="organization-context",
                role="member",
            ),
            role="member",
        )
    )


def test_email_register_waits_for_confirmation(monkeypatch):
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.setenv("NODE_ENV", "development")
    cursor = _FakeCursor([])
    monkeypatch.setattr(v1, "tenant_connection", lambda *_args, **_kwargs: _FakeConnection(cursor))
    started = v1.register_email_account(
        EmailRegisterRequest(email="Ada@Fund.VC", password="StrongPass2026!", display_name="Ada Partner"),
        _auth_request("ada@fund.vc"),
    )
    assert started["status"] == "confirmation_required"
    assert "user" not in started
    # The browser secret must never travel in the emailed link.
    assert started["binding"] not in started["preview_url"]
    params = cursor.executed[1][1]
    assert params[1] == "ada@fund.vc"
    assert "StrongPass2026!" not in params


@pytest.mark.parametrize(("return_to", "expected"), [
    ("/accept-invitation?organizationId=org-1", "/accept-invitation?organizationId=org-1"),
    ("https://attacker.example/", "/"),
    ("//attacker.example/", "/"),
])
def test_confirmation_link_returns_only_to_pages_of_this_site(monkeypatch, return_to, expected):
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.setenv("NODE_ENV", "development")
    monkeypatch.setattr(v1, "tenant_connection", lambda *_args, **_kwargs: _FakeConnection(_FakeCursor([])))
    started = v1.register_email_account(
        EmailRegisterRequest(
            email="ada@fund.vc", password="StrongPass2026!", display_name="Ada Partner", return_to=return_to,
        ),
        _auth_request("ada@fund.vc"),
    )
    assert parse_qs(urlsplit(started["preview_url"]).query)["return_to"] == [expected]


def test_registration_is_refused_without_leaking_a_link_when_email_is_unconfigured(monkeypatch):
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.setenv("NODE_ENV", "production")
    monkeypatch.setattr(v1, "tenant_connection", lambda *_args, **_kwargs: _FakeConnection(_FakeCursor([])))
    started = v1.register_email_account(
        EmailRegisterRequest(email="ada@fund.vc", password="StrongPass2026!", display_name="Ada Partner"),
        _auth_request("ada@fund.vc"),
    )
    assert started["status"] == "unconfigured"
    assert "preview_url" not in started


def test_email_login_requires_correct_password_and_verified_email(monkeypatch):
    stored_hash = hash_password("StrongPass2026!")
    verified_at = datetime(2026, 12, 3, tzinfo=timezone.utc)

    def login(password, email_verified_at):
        cursor = _FakeCursor([("user:ada@fund.vc", "ada@fund.vc", "Ada Partner", stored_hash, email_verified_at)])
        monkeypatch.setattr(v1, "tenant_connection", lambda *_args, **_kwargs: _FakeConnection(cursor))
        return v1.login_email_account(
            EmailLoginRequest(email="ada@fund.vc", password=password), _auth_request("ada@fund.vc"),
        )

    assert login("StrongPass2026!", verified_at)["user"]["user_id"] == "user:ada@fund.vc"
    for password, email_verified_at in (("WrongPassword!", verified_at), ("StrongPass2026!", None)):
        with pytest.raises(HTTPException) as err:
            login(password, email_verified_at)
        assert err.value.status_code == 401


def test_magic_link_request_and_verify(monkeypatch):
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.setenv("NODE_ENV", "development")
    req_cursor = _FakeCursor([])
    monkeypatch.setattr(v1, "tenant_connection", lambda *_args, **_kwargs: _FakeConnection(req_cursor))
    sent = v1.request_magic_link(MagicLinkRequest(email="scout@angel.io", return_to="/"), _auth_request("scout@angel.io"))
    assert sent["status"] == "sent"
    assert sent["delivery_mode"] == "dev_preview"
    assert "token=" in str(sent["preview_url"])

    verify_cursor = _FakeCursor([("user:scout@angel.io", "scout@angel.io", "scout")])
    monkeypatch.setattr(v1, "tenant_connection", lambda *_args, **_kwargs: _FakeConnection(verify_cursor))
    verified = v1.verify_magic_link(MagicLinkVerifyRequest(token="a" * 32), _auth_request("scout@angel.io"))
    assert verified["user"]["email"] == "scout@angel.io"
    assert verified["user"]["provider"] == "magic_link"

    expired_cursor = _FakeCursor([None])
    monkeypatch.setattr(v1, "tenant_connection", lambda *_args, **_kwargs: _FakeConnection(expired_cursor))
    with pytest.raises(HTTPException) as err:
        v1.verify_magic_link(MagicLinkVerifyRequest(token="b" * 32), _auth_request("scout@angel.io"))
    assert err.value.status_code == 400


def test_self_serve_organization_creation_and_limit(monkeypatch):
    cursor = _FakeCursor([
        ("org_abc123", "Northstar Seed", "fund", "Seed B2B infra", None, None, "active"),
    ])
    monkeypatch.setattr(v1, "tenant_connection", lambda *_args, **_kwargs: _FakeConnection(cursor))
    monkeypatch.setattr(v1, "list_user_organizations", lambda _identity: [
        {"id": "org_abc123", "name": "Northstar Seed", "deleted_at": None, "purge_after": None, "deletion_status": "active", "role": "admin"},
    ])
    created = v1.create_organization(
        OrganizationCreate(name="Northstar Seed", fund_type="fund", thesis_summary="Seed B2B infra"),
        _auth_request("gp@northstar.vc"),
    )
    assert created["role"] == "admin"
    assert created["organization"]["name"] == "Northstar Seed"
    assert len(created["organizations"]) == 1

    class _LimitCursor(_FakeCursor):
        def execute(self, query: str, params=()):
            raise RuntimeError("organization_limit_reached")

    monkeypatch.setattr(v1, "tenant_connection", lambda *_args, **_kwargs: _FakeConnection(_LimitCursor([])))
    with pytest.raises(HTTPException) as err:
        v1.create_organization(
            OrganizationCreate(name="Sixth Fund", fund_type="solo"),
            _auth_request("gp@northstar.vc"),
        )
    assert err.value.status_code == 403


def test_dynamic_worker_discovers_organizations_and_respects_denylist(monkeypatch):
    monkeypatch.delenv("VC_BRAIN_WORKER_ORGANIZATION_IDS", raising=False)
    monkeypatch.setenv("VC_BRAIN_WORKER_BLOCKED_ORGANIZATION_IDS", "org-noisy")
    monkeypatch.setattr(worker, "discover_active_organization_ids", lambda limit=100: ["org-a", "org-b"])

    seen: list[str] = []

    class _FakeJobs:
        def enqueue_due_watchlist_refreshes(self, _org_id: str):
            return 0

        def claim_next(self, org_id: str, _worker_id: str, **_kwargs):
            seen.append(org_id)
            return None

    w = worker.BoundedWorker(jobs=_FakeJobs())
    assert w._explicit_allowlist is False
    monkeypatch.setattr("api.notification_worker.deliver_one_slack_notification", lambda *_args: False)
    assert w.run_once() is False
    assert seen == ["org-a", "org-b"]

    # Explicit allowlist honors blocked denylist too
    w_allow = worker.BoundedWorker(organization_ids=["org-a", "org-noisy", "org-c"], jobs=_FakeJobs())
    assert w_allow._current_organizations() == ["org-a", "org-c"]

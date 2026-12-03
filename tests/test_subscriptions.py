"""Tests for Phase 3 subscription catalog, entitlements, and payment-free upgrade requests."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

import api.v1 as v1
from api.schemas.v1 import SubscriptionUpgradeRequestCreate


class _FakeCursor:
    def __init__(self, fetchone_seq=None, fetchall_seq=None):
        self._ones = list(fetchone_seq or [])
        self._alls = list(fetchall_seq or [])
        self.executed = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def execute(self, query, params=()):
        self.executed.append((query, params))

    def fetchone(self):
        return self._ones.pop(0) if self._ones else None

    def fetchall(self):
        return self._alls.pop(0) if self._alls else []


class _FakeConnection:
    def __init__(self, cursor: _FakeCursor):
        self._cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def cursor(self):
        return self._cursor


def _request(role: str = "admin"):
    return SimpleNamespace(
        state=SimpleNamespace(
            identity=SimpleNamespace(user_id="user:gp@fund.vc", email="gp@fund.vc", organization_id="org-1", role=role),
            role=role,
        )
    )


@pytest.mark.parametrize("role", ["admin", "member", "viewer"])
def test_get_organization_subscription_returns_plan_usage_and_catalog(monkeypatch, role):
    now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
    cursor = _FakeCursor(
        fetchone_seq=[
            ("free", "active", 1, Decimal("2.0"), Decimal("1.0"), 26_214_400, 10, {"lexical_search": True}, now),
            (1,),
            (0,),
            (3,),
            (1_048_576,),
            (Decimal("0.42"),),
        ],
        fetchall_seq=[
            [],  # falls back cleanly to DEFAULT_PLAN_CATALOG
            [("subreq_1", "free", "team", 5, "Seed fund pilot", "pending", now)],
        ],
    )
    monkeypatch.setattr(v1, "tenant_connection", lambda *_args, **_kwargs: _FakeConnection(cursor))

    result = v1.get_organization_subscription(_request(role))
    assert result["billing_status"] == "payments_coming_soon"
    assert result["subscription"]["plan_code"] == "free"
    assert result["subscription"]["seat_limit"] == 1
    assert result["usage"]["active_seats"] == 1
    assert result["usage"]["evaluations_this_month"] == 3
    assert result["usage"]["storage_used_bytes"] == 1_048_576
    assert result["usage"]["ai_spend_month_usd"] == 0.42
    assert [p["code"] for p in result["plans"]] == ["free", "pro", "team", "enterprise"]
    assert len(result["upgrade_requests"]) == 1


def test_admin_can_submit_payment_free_upgrade_request(monkeypatch):
    now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
    cursor = _FakeCursor(fetchone_seq=[("free",), (now,)])
    monkeypatch.setattr(v1, "tenant_connection", lambda *_args, **_kwargs: _FakeConnection(cursor))

    result = v1.create_subscription_upgrade_request(
        SubscriptionUpgradeRequestCreate(requested_plan_code="team", team_size_estimate=6, note="Need Slack + 6 seats"),
        _request("admin"),
    )
    assert result["billing_status"] == "payments_coming_soon"
    assert result["request"]["current_plan_code"] == "free"
    assert result["request"]["requested_plan_code"] == "team"
    assert result["request"]["team_size_estimate"] == 6
    assert "No payment has been collected" in result["message"]


@pytest.mark.parametrize("role", ["member", "viewer"])
def test_non_admin_cannot_submit_upgrade_request(monkeypatch, role):
    monkeypatch.setattr(v1, "tenant_connection", lambda *_args, **_kwargs: pytest.fail("DB must not be touched"))
    with pytest.raises(HTTPException) as err:
        v1.create_subscription_upgrade_request(
            SubscriptionUpgradeRequestCreate(requested_plan_code="pro"),
            _request(role),
        )
    assert err.value.status_code == 403


def test_upgrade_request_rejects_same_plan_and_invalid_schema(monkeypatch):
    cursor = _FakeCursor(fetchone_seq=[("pro",)])
    monkeypatch.setattr(v1, "tenant_connection", lambda *_args, **_kwargs: _FakeConnection(cursor))
    with pytest.raises(HTTPException) as err:
        v1.create_subscription_upgrade_request(
            SubscriptionUpgradeRequestCreate(requested_plan_code="pro"),
            _request("admin"),
        )
    assert err.value.status_code == 409

    with pytest.raises(ValidationError):
        SubscriptionUpgradeRequestCreate(requested_plan_code="free")

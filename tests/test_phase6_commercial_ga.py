"""Tests for Phase 6 Commercial GA infrastructure: opt-in Stripe adapter, isolated PDF parser,
Enterprise SSO configuration, human-reviewed metric extraction, and benchmark governance CLI.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import api.v1 as v1
from api.billing_adapter import (
    WebhookSignatureError,
    stripe_billing_enabled,
    verify_stripe_webhook_signature,
)
from api.pdf_service import pdf_app
from api.schemas.v1 import CheckoutSessionRequest, MetricSuggestionReview, SsoConfigUpdate
from scripts.prepare_held_out_benchmark import build_registry_entry, canonical_dataset_sha256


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


def test_stripe_billing_is_disabled_by_default_and_blocks_checkout(monkeypatch):
    monkeypatch.delenv("VC_BRAIN_STRIPE_ENABLED", raising=False)
    assert stripe_billing_enabled() is False
    with pytest.raises(HTTPException) as err:
        v1.start_subscription_checkout(CheckoutSessionRequest(plan_code="pro"), _request("admin"))
    assert err.value.status_code == 503


def test_stripe_webhook_hmac_verification_accepts_valid_and_rejects_tampered_or_stale():
    secret = "whsec_test_signing_secret_123456"
    payload = b'{"id":"evt_1","type":"checkout.session.completed"}'
    now = 1_760_000_000
    sig = hmac.new(secret.encode(), f"{now}.".encode() + payload, hashlib.sha256).hexdigest()
    header = f"t={now},v1={sig}"

    verify_stripe_webhook_signature(payload, header, secret=secret, now=now + 10)

    with pytest.raises(WebhookSignatureError):
        verify_stripe_webhook_signature(payload + b" ", header, secret=secret, now=now + 10)

    with pytest.raises(WebhookSignatureError):
        verify_stripe_webhook_signature(payload, header, secret=secret, now=now + 600)


def test_isolated_pdf_parser_service_requires_token_and_extracts_text(monkeypatch):
    token = "pdf-internal-shared-secret-token-2026"
    monkeypatch.setenv("VC_BRAIN_PDF_SERVICE_TOKEN", token)
    client = TestClient(pdf_app)

    assert client.get("/health").status_code == 200
    unauth = client.post("/extract", files={"file": ("deck.txt", b"ARR is $2.5M", "text/plain")})
    assert unauth.status_code == 401

    ok = client.post(
        "/extract",
        headers={"X-PDF-Service-Token": token},
        files={"file": ("deck.txt", b"ARR is $2.5M with 40 enterprise customers", "text/plain")},
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["pages"][0]["extraction_method"] == "selectable_text"
    assert "$2.5M" in body["text"]


def test_enterprise_sso_configuration_is_admin_only_and_encrypts_secrets(monkeypatch):
    from cryptography.fernet import Fernet

    monkeypatch.setenv("VC_BRAIN_WEBHOOK_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(v1, "tenant_connection", lambda *_args, **_kwargs: pytest.fail("Non-admin must be blocked"))
    with pytest.raises(HTTPException) as err:
        v1.get_sso_integration(_request("member"))
    assert err.value.status_code == 403

    cursor = _FakeCursor()
    monkeypatch.setattr(v1, "tenant_connection", lambda *_args, **_kwargs: _FakeConnection(cursor))
    saved = v1.upsert_sso_integration(
        SsoConfigUpdate(
            protocol="oidc",
            issuer_url="https://idp.fund.example.com",
            client_id="vc-brain-enterprise",
            client_secret="super-secret-oidc-key",
            email_domains=["@Fund.Example.com"],
            enabled=True,
        ),
        _request("admin"),
    )
    assert saved["configured"] is True
    assert saved["email_domains"] == ["fund.example.com"]
    assert "super-secret-oidc-key" not in json.dumps(saved)
    assert "super-secret-oidc-key" not in str(cursor.executed[0][1])


def test_metric_extraction_suggestions_and_human_review_gate(monkeypatch):
    now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
    cursor = _FakeCursor(
        fetchone_seq=[("comp-1",), (now,), (now,)],
        fetchall_seq=[[("ev-1", "Reached ARR of $1.5M across 18 paying customers with 82% gross margin.")]],
    )
    monkeypatch.setattr(v1, "tenant_connection", lambda *_args, **_kwargs: _FakeConnection(cursor))
    extracted = v1.extract_metric_suggestions("comp-1", _request("member"))
    assert extracted["created_count"] >= 2
    names = {s["metric_name"]: s["extracted_value"] for s in extracted["suggestions"]}
    assert names["ARR"] == 1_500_000.0
    assert names["Customers"] == 18.0

    review_cursor = _FakeCursor(fetchone_seq=[("ARR", Decimal("1500000"), "USD")])
    monkeypatch.setattr(v1, "tenant_connection", lambda *_args, **_kwargs: _FakeConnection(review_cursor))
    reviewed = v1.review_metric_suggestion("comp-1", "msug_1", MetricSuggestionReview(decision="accepted"), _request("member"))
    assert reviewed["status"] == "accepted"
    assert reviewed["extracted_value"] == 1_500_000.0

    monkeypatch.setattr(v1, "tenant_connection", lambda *_args, **_kwargs: pytest.fail("Viewer must be blocked"))
    with pytest.raises(HTTPException) as err:
        v1.review_metric_suggestion("comp-1", "msug_1", MetricSuggestionReview(decision="accepted"), _request("viewer"))
    assert err.value.status_code == 403


def test_prepare_held_out_benchmark_canonical_fingerprint_and_registry(tmp_path: Path):
    sample = tmp_path / "held_out.json"
    sample.write_text(json.dumps({"scenarios": [{"id": "s1"}], "version": 1}), encoding="utf-8")
    digest, data = canonical_dataset_sha256(sample)
    assert len(digest) == 64
    assert data["version"] == 1
    reg = build_registry_entry(
        dataset_name="held-out-v1",
        sha256_hex=digest,
        reviewer="qa-lead",
        review_record="AUDIT-2026-01",
        approved_at="2026-12-03",
    )
    assert reg["approved_datasets"][0]["sha256"] == digest

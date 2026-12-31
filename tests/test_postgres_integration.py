"""API behaviour against a real, migrated PostgreSQL.

The rest of the suite replaces the database with fakes, so a query that names a
missing column still passes there. These tests send signed HTTP requests through
the real application and execute the real SQL as the restricted runtime role.

They write rows, so they run only when asked:

    VC_BRAIN_RUN_POSTGRES_TESTS=1 pytest tests/test_postgres_integration.py

with ``VC_BRAIN_MIGRATION_DATABASE_URL`` and ``VC_BRAIN_DATABASE_URL`` pointing at a
disposable database that ``scripts/migrate_postgres.py`` has migrated.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

if os.getenv("VC_BRAIN_RUN_POSTGRES_TESTS") != "1":
    pytest.skip("Set VC_BRAIN_RUN_POSTGRES_TESTS=1 to use a disposable PostgreSQL", allow_module_level=True)

import psycopg
from fastapi.testclient import TestClient

import agents.investor_chat_agent as chat_agent
from api.main import app

SECRET = "integration-test-secret-with-32-bytes-or-more"
PASSWORD = "Correct-Horse-2026"


def _assertion(user_id: str, email: str, organization_id: str) -> str:
    now = int(time.time())

    def encode(value: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()

    body = f"{encode({'alg': 'HS256', 'typ': 'JWT'})}." + encode({
        "iss": "vc-brain-web", "aud": "vc-brain-api", "sub": user_id, "email": email,
        "org_id": organization_id, "role": "member", "iat": now, "exp": now + 60, "jti": uuid.uuid4().hex,
    })
    signature = hmac.new(SECRET.encode(), body.encode(), hashlib.sha256).digest()
    return f"{body}.{base64.urlsafe_b64encode(signature).rstrip(b'=').decode()}"


@pytest.fixture(scope="module")
def client():
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("VC_BRAIN_INTERNAL_JWT_SECRET", SECRET)
        patch.setenv("VC_BRAIN_RUN_BOUNDED_WORKER", "false")
        patch.setenv("NODE_ENV", "test")
        for name in ("RESEND_API_KEY", "OPENAI_API_KEY", "TAVILY_API_KEY"):
            patch.delenv(name, raising=False)
        with TestClient(app, raise_server_exceptions=False) as test_client:
            yield test_client


@pytest.fixture
def owner():
    with psycopg.connect(os.environ["VC_BRAIN_MIGRATION_DATABASE_URL"], autocommit=True) as connection:
        yield connection


def _email(name: str) -> str:
    return f"{name}-{uuid.uuid4().hex[:10]}@example.com"


def _auth(client, path: str, body: dict):
    token = _assertion("user:auth-bff@vcbrain.internal", "auth-bff@vcbrain.internal", "auth-context")
    return client.post(f"/api/v1/auth/{path}", json=body, headers={"Authorization": f"Bearer {token}"})


def _link_token(response) -> str:
    return parse_qs(urlsplit(response.json()["preview_url"]).query)["token"][0]


def _register(client, email: str, password: str = PASSWORD):
    return _auth(client, "register", {"email": email, "password": password, "display_name": "Ada Partner"})


def _login(client, email: str, password: str = PASSWORD) -> int:
    return _auth(client, "login", {"email": email, "password": password}).status_code


def _magic_sign_in(client, email: str) -> dict:
    sent = _auth(client, "magic-link/request", {"email": email})
    verified = _auth(client, "magic-link/verify", {"token": _link_token(sent)})
    assert verified.status_code == 200, verified.text
    return verified.json()["user"]


def test_registration_takes_effect_only_after_confirmation_in_the_same_browser(client):
    email = _email("new")
    started = _register(client, email)
    assert started.status_code == 202
    assert "user" not in started.json()
    assert _login(client, email) == 401

    body = {"token": _link_token(started), "binding": started.json()["binding"]}
    confirmed = _auth(client, "register/confirm", body)
    assert confirmed.json()["registration_applied"] is True
    assert confirmed.json()["user"]["display_name"] == "Ada Partner"
    assert _login(client, email) == 200
    assert _auth(client, "register/confirm", body).status_code == 400


def test_registering_someone_elses_email_never_gives_access(client):
    email = _email("victim")
    _magic_sign_in(client, email)

    attack = _register(client, email, "Attacker-Chosen-1")
    assert attack.status_code == 202
    assert _login(client, email, "Attacker-Chosen-1") == 401

    # The owner opens the unexpected email in their own browser, without the binding.
    opened = _auth(client, "register/confirm", {"token": _link_token(attack)})
    assert opened.json()["user"]["email"] == email
    assert opened.json()["registration_applied"] is False
    assert _login(client, email, "Attacker-Chosen-1") == 401


def test_registering_again_does_not_reveal_or_change_an_existing_password(client):
    email = _email("existing")
    first = _register(client, email)
    _auth(client, "register/confirm", {"token": _link_token(first), "binding": first.json()["binding"]})

    second = _register(client, email, "Attacker-Chosen-1")
    assert second.status_code == first.status_code
    assert second.json().keys() == first.json().keys()
    opened = _auth(client, "register/confirm", {"token": _link_token(second), "binding": "x" * 43})
    assert opened.json()["registration_applied"] is False
    assert _login(client, email) == 200
    assert _login(client, email, "Attacker-Chosen-1") == 401


def test_microsoft_email_claim_cannot_select_an_account(client):
    email = _email("ms-victim")
    _magic_sign_in(client, email)
    claim = {"provider": "microsoft", "email": email, "display_name": "Mallory"}
    attacker = {**claim, "provider_subject": f"evil-tenant:{uuid.uuid4()}"}
    attack = _auth(client, "oauth/resolve", attacker)
    assert attack.json()["status"] == "confirmation_required"
    assert "user" not in attack.json()
    _auth(client, "register/confirm", {"token": _link_token(attack)})
    assert _auth(client, "oauth/resolve", attacker).json()["status"] == "confirmation_required"


def test_confirmed_microsoft_identity_follows_its_subject_not_its_email(client):
    email = _email("ms-user")
    identity = {
        "provider": "microsoft", "email": email, "display_name": "Ada",
        "provider_subject": f"tenant:{uuid.uuid4()}",
    }
    started = _auth(client, "oauth/resolve", identity)
    _auth(client, "register/confirm", {"token": _link_token(started), "binding": started.json()["binding"]})

    moved = _auth(client, "oauth/resolve", {**identity, "email": _email("other-person")}).json()
    assert moved["status"] == "linked"
    assert moved["user"]["email"] == email


def test_unverified_password_write_path_is_gone(owner):
    assert owner.execute(
        "SELECT to_regprocedure('vc_upsert_auth_user(text,text,text,boolean)')"
    ).fetchone()[0] is None


@pytest.fixture
def workspace(client, owner):
    """A self-serve workspace holding one company with evidence, a claim and spend."""
    email = _email("gp")
    user = _magic_sign_in(client, email)

    def headers(organization_id: str) -> dict:
        return {"Authorization": f"Bearer {_assertion(user['user_id'], email, organization_id)}"}

    created = client.post(
        "/api/v1/organizations", json={"name": "Integration Fund", "fund_type": "fund"},
        headers=headers("organization-context"),
    )
    assert created.status_code == 201, created.text
    org = created.json()["organization"]["id"]
    key = uuid.uuid4().hex[:10]
    company, evaluation, evidence, job = (f"{kind}-{key}" for kind in ("company", "evaluation", "evidence", "job"))
    owner.execute(
        "INSERT INTO vc_companies(id,organization_id,name,normalized_name,created_by) VALUES (%s,%s,'Acme',%s,%s)",
        (company, org, f"acme-{key}", user["user_id"]),
    )
    owner.execute(
        "INSERT INTO vc_evaluations(id,organization_id,company_id,run_number,input_json,created_by) "
        "VALUES (%s,%s,%s,1,'{}',%s)",
        (evaluation, org, company, user["user_id"]),
    )
    owner.execute(
        "INSERT INTO vc_evidence(id,organization_id,evaluation_id,source_category,source_name,excerpt,provenance) "
        "VALUES (%s,%s,%s,'deck','Deck p.2','Acme reached $1.2M ARR in 2026','founder_assertion')",
        (evidence, org, evaluation),
    )
    owner.execute(
        "INSERT INTO vc_claims(id,organization_id,evaluation_id,claim_text,source_kind,status) "
        "VALUES (%s,%s,%s,'ARR is $1.2M','founder_assertion','unverified')",
        (f"claim-{key}", org, evaluation),
    )
    owner.execute(
        "INSERT INTO vc_jobs(id,organization_id,job_type,status,idempotency_key,created_by) "
        "VALUES (%s,%s,'evaluation','queued',%s,%s)",
        (job, org, key, user["user_id"]),
    )
    owner.execute(
        "INSERT INTO vc_usage_reservations(id,organization_id,job_id,provider,estimated_usd,settled_usd) VALUES "
        "(%s,%s,%s,'attempt_1',0.50,0.20), (%s,%s,%s,'attempt_2',0.30,NULL)",
        (f"usage-1-{key}", org, job, f"usage-2-{key}", org, job),
    )
    return SimpleNamespace(
        org=org, company=company, evaluation=evaluation, evidence=evidence, job=job, headers=headers(org),
    )


def test_subscription_counts_settled_and_outstanding_spend(client, workspace):
    response = client.get("/api/v1/subscription", headers=workspace.headers)
    assert response.status_code == 200, response.text
    assert response.json()["subscription"]["plan_code"] == "free"
    assert response.json()["usage"]["ai_spend_month_usd"] == 0.5


def test_investor_chat_reads_the_ledger_and_replays_the_whole_turn(client, workspace, monkeypatch):
    seen = {}

    def answer(dossier, question, history=None):
        seen.update(dossier, history=history)
        return {
            "status": "available", "answer": f"Reply to {question}",
            "reasoning_steps": [], "cited_evidence_ids": [workspace.evidence],
        }

    monkeypatch.setattr(chat_agent, "answer_dossier_question", answer)
    url = f"/api/v1/companies/{workspace.company}/chat"
    for number in range(5):
        body = {"question": f"Question number {number}?", "external_processing_acknowledged": True}
        headers = {**workspace.headers, "Idempotency-Key": f"integration-{number}"}
        posted = client.post(url, json=body, headers=headers)
        assert posted.status_code == 201, posted.text
    assert [item["evidence_id"] for item in seen["evidence"]] == [workspace.evidence]
    assert [item["claim_text"] for item in seen["claims"]] == ["ARR is $1.2M"]
    assert [item["role"] for item in seen["history"]] == ["user", "assistant"] * 3

    replay = client.post(url, json=body, headers=headers).json()
    assert replay["replayed"] is True
    assert [m["message_id"] for m in replay["messages"]] == [m["message_id"] for m in posted.json()["messages"]]

    listed = client.get(url, headers=workspace.headers).json()["messages"]
    assert [m["role"] for m in listed] == ["user", "assistant"] * 5


def test_metric_extraction_reads_the_ledger(client, workspace):
    response = client.post(
        f"/api/v1/companies/{workspace.company}/metric-suggestions", headers=workspace.headers,
    )
    assert response.status_code == 201, response.text
    assert workspace.evidence in {item["evidence_id"] for item in response.json()["suggestions"]}


def test_company_search_reports_the_saved_pipeline_stage(client, workspace, owner):
    owner.execute("UPDATE vc_companies SET pipeline_stage='diligence' WHERE id=%s", (workspace.company,))
    response = client.get("/api/v1/companies/search", params={"q": "Acme"}, headers=workspace.headers)
    assert response.status_code == 200, response.text
    stages = {item["company_id"]: item["pipeline_stage"] for item in response.json()["results"]}
    assert stages == {workspace.company: "diligence"}


def test_every_read_route_executes_on_the_real_schema(client, workspace):
    """A read may refuse or find nothing, but it must never crash on its own SQL."""
    values = {
        "company_id": workspace.company, "evaluation_id": workspace.evaluation,
        "job_id": workspace.job, "artifact_id": "missing-artifact",
    }
    failures, checked = [], 0
    for path, operations in app.openapi()["paths"].items():
        if "get" not in operations or not path.startswith("/api/v1/"):
            continue
        checked += 1
        response = client.get(path.format(**values), params={"q": "Acme"}, headers=workspace.headers)
        if response.status_code >= 500:
            failures.append((path, response.status_code, response.text[:200]))
    assert checked > 25
    assert failures == []


def test_worker_discovers_organizations_with_queued_jobs(workspace):
    from api.worker import discover_active_organization_ids

    assert workspace.org in discover_active_organization_ids(limit=500)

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
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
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
        user=user["user_id"], org=org, company=company, evaluation=evaluation, evidence=evidence, job=job, headers=headers(org),
    )


def test_usage_shows_the_shared_allowance_and_all_spend(client, owner, workspace):
    # An old subscription row must not give one workspace more than the others.
    owner.execute(
        "UPDATE vc_organization_subscriptions SET plan_code='team', seat_limit=10, monthly_evaluations_limit=500, "
        "monthly_ai_cap_usd=150 WHERE organization_id=%s", (workspace.org,),
    )
    response = client.get("/api/v1/usage", headers=workspace.headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["limits"] == {
        "seats": 5, "evaluations_per_month": 10, "ai_usd_per_month": 2.0, "ai_usd_per_day": 1.0, "storage_bytes": 26214400,
    }
    assert body["usage"]["ai_spend_month_usd"] == 0.5  # settled and outstanding
    assert (body["usage"]["active_seats"], body["usage"]["evaluations_this_month"]) == (1, 1)
    resets_at = datetime.fromisoformat(body["resets_at"])
    assert resets_at.day == 1 and resets_at > datetime.now(timezone.utc)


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


@pytest.fixture
def budget(owner, workspace):
    """Turn spending on with roomy caps; each test tightens the one it checks."""
    # Other tests leave spend behind, so the platform cap is set relative to it.
    owner.execute(
        "UPDATE vc_platform_budget SET daily_limit_usd=100000, monthly_limit_usd=100000, spending_enabled=true WHERE id=1"
    )
    owner.execute(
        "UPDATE vc_organization_budgets SET daily_limit_usd=1000, monthly_limit_usd=1000, "
        "storage_limit_bytes=1000000000, spending_enabled=true WHERE organization_id=%s",
        (workspace.org,),
    )
    yield workspace
    owner.execute("UPDATE vc_platform_budget SET daily_limit_usd=0, monthly_limit_usd=0, spending_enabled=false WHERE id=1")


@pytest.fixture
def set_limits(owner):
    """Change the shared allowance for one test. Every workspace has the same one."""
    columns = "seat_limit, monthly_ai_cap_usd, daily_ai_cap_usd, storage_cap_bytes, monthly_evaluations_limit"
    before = owner.execute(f"SELECT {columns} FROM vc_subscription_plans WHERE code='free'").fetchone()

    def change(**limits) -> None:
        for column, value in limits.items():
            owner.execute(
                psycopg.sql.SQL("UPDATE vc_subscription_plans SET {}=%s WHERE code='free'").format(
                    psycopg.sql.Identifier(column)),
                (value,),
            )

    yield change
    owner.execute(
        f"UPDATE vc_subscription_plans SET ({columns}) = (%s,%s,%s,%s,%s) WHERE code='free'", before
    )


def _reserve(org: str, amount: str) -> bool:
    from api.database import tenant_connection

    with tenant_connection(org) as connection:
        return connection.execute(
            "SELECT vc_reserve_semantic_embedding_usage(%s,%s,%s)", (org, uuid.uuid4().hex, amount)
        ).fetchone()[0]


@pytest.mark.parametrize("tight", ["platform", "organization", "allowance"])
def test_the_lowest_ai_cap_holds_against_simultaneous_calls(owner, budget, set_limits, tight):
    # The workspace fixture has already spent 0.50, so 0.50 is left under a cap of 1.
    if tight == "platform":
        spent = owner.execute(
            "SELECT (SELECT COALESCE(sum(COALESCE(settled_usd,estimated_usd)),0) FROM vc_platform_usage_reservations) + "
            "(SELECT COALESCE(sum(COALESCE(settled_usd,estimated_usd)),0) FROM vc_semantic_embedding_reservations)"
        ).fetchone()[0]
        set_limits(daily_ai_cap_usd=1000, monthly_ai_cap_usd=1000)
        owner.execute("UPDATE vc_platform_budget SET monthly_limit_usd=%s WHERE id=1", (spent + Decimal("0.5"),))
    elif tight == "organization":
        set_limits(daily_ai_cap_usd=1000, monthly_ai_cap_usd=1000)
        owner.execute("UPDATE vc_organization_budgets SET monthly_limit_usd=1 WHERE organization_id=%s", (budget.org,))
    with ThreadPoolExecutor(4) as pool:
        granted = list(pool.map(lambda _: _reserve(budget.org, "0.2"), range(8)))
    assert granted.count(True) == 2


@pytest.fixture
def live_model(monkeypatch):
    """A provider that answers any schema and counts how often it was paid."""
    from utils import openai_client

    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        name = kwargs["response_format"]["json_schema"]["name"]
        content = (
            {"steps": [{"label": "Read", "content": "Read it."}], "answer": "ARR is $1.2M.", "cited_evidence_ids": []}
            if name == "InvestorChatResponse"
            else {"sector": None, "geography": None, "stage": None, "pipeline_stage": None, "keywords": ["Acme"]}
        )
        return SimpleNamespace(
            usage=SimpleNamespace(prompt_tokens=1000, completion_tokens=100),
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(content), refusal=None))],
        )

    fake = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(openai_client, "_client", fake)
    monkeypatch.setenv("VC_BRAIN_OPENAI_INPUT_USD_PER_1M", "2.5")
    monkeypatch.setenv("VC_BRAIN_OPENAI_OUTPUT_USD_PER_1M", "10")
    return calls


def _chat(client, workspace):
    return client.post(
        f"/api/v1/companies/{workspace.company}/chat",
        json={"question": "What is the ARR?", "external_processing_acknowledged": True},
        headers={**workspace.headers, "Idempotency-Key": uuid.uuid4().hex},
    ).json()["messages"][1]


def _ai_search(client, workspace) -> str:
    return client.get(
        "/api/v1/companies/nl-search",
        params={"q": "Acme", "use_ai_filters": True, "external_processing_acknowledged": True},
        headers=workspace.headers,
    ).json()["status"]


def test_chat_and_ai_search_are_paid_from_the_budget_and_stop_with_it(client, owner, budget, live_model):
    assert _chat(client, budget)["provider_status"] == "available"
    assert _ai_search(client, budget) == "ai_parsed"
    # 1000 input tokens at 2.50 and 100 output tokens at 10, per million, twice.
    settled = owner.execute(
        "SELECT sum(settled_usd), bool_or(outcome_uncertain) FROM vc_semantic_embedding_reservations WHERE organization_id=%s",
        (budget.org,),
    ).fetchone()
    assert settled == (Decimal("0.007000000"), False)
    usage = client.get("/api/v1/usage", headers=budget.headers).json()["usage"]
    assert usage["ai_spend_month_usd"] == pytest.approx(0.507)

    owner.execute("UPDATE vc_organization_budgets SET spending_enabled=false WHERE organization_id=%s", (budget.org,))
    refused = _chat(client, budget)
    assert refused["provider_status"] == "budget_exhausted"
    assert "No AI call was made" in refused["content"]
    assert _ai_search(client, budget) == "budget_exhausted"
    assert len(live_model) == 2


def _submit(client, workspace, name: str):
    return client.post(
        "/api/v1/intake",
        json={"intent": "new_company", "founder_name": "Ada", "company_name": name,
              "deck_text": "Deck", "confirmed_distinct_company": True, "external_processing_acknowledged": True},
        headers={**workspace.headers, "Idempotency-Key": uuid.uuid4().hex},
    )


def test_monthly_evaluations_stop_at_the_limit(client, owner, workspace, set_limits):
    set_limits(monthly_evaluations_limit=3)  # the fixture has used one
    with ThreadPoolExecutor(4) as pool:
        responses = list(pool.map(lambda n: _submit(client, workspace, f"Company {n} {uuid.uuid4().hex}"), range(5)))
    assert sorted(r.status_code for r in responses) == [202, 202, 429, 429, 429], [r.text for r in responses]
    refused = next(r for r in responses if r.status_code == 429)
    assert refused.json()["detail"]["code"] == "monthly_evaluation_limit"
    assert "all 3 of its evaluations" in refused.json()["detail"]["message"]
    assert owner.execute("SELECT count(*) FROM vc_evaluations WHERE organization_id=%s", (workspace.org,)).fetchone()[0] == 3

    set_limits(monthly_evaluations_limit=None)
    assert _submit(client, workspace, "One more company").status_code == 202


def _invite(client, workspace, email: str):
    return client.post("/api/v1/invitations", json={"email": email, "role": "member"}, headers=workspace.headers)


def _accept(client, org: str, email: str, token: str):
    user = _magic_sign_in(client, email)
    headers = {"Authorization": f"Bearer {_assertion(user['user_id'], email, org)}"}
    return client.post("/api/v1/invitations/accept", json={"token": token}, headers=headers)


def test_seats_stop_at_the_limit(client, workspace, set_limits):
    first, second = _email("seat"), _email("seat")
    set_limits(seat_limit=2)
    invited = _invite(client, workspace, first)
    assert invited.status_code == 201, invited.text
    refused = _invite(client, workspace, second)
    assert refused.status_code == 409
    assert "2 seats" in refused.json()["detail"]
    # Sending the same person a fresh link takes no second seat.
    invited = _invite(client, workspace, first)
    assert invited.status_code == 201

    set_limits(seat_limit=1)
    assert _accept(client, workspace.org, first, invited.json()["token"]).status_code == 409
    set_limits(seat_limit=2)
    assert _accept(client, workspace.org, first, invited.json()["token"]).status_code == 200


def test_storage_stops_at_the_limit(budget, set_limits):
    from api.database import tenant_connection

    def reserve(size: int) -> str:
        with tenant_connection(budget.org) as connection:
            return connection.execute(
                "SELECT vc_reserve_artifact_storage(%s,%s,'print',%s,%s,%s)",
                (budget.org, uuid.uuid4().hex, size, 10**12, budget.user),
            ).fetchone()[0]

    set_limits(storage_cap_bytes=1000)
    assert [reserve(600), reserve(600), reserve(400)] == ["reserved", "quota_exceeded", "reserved"]


def test_sign_in_emails_stop_per_address_and_per_day(client, owner, monkeypatch):
    known, unknown = _email("known"), _email("unknown")
    _magic_sign_in(client, known)
    # Every kind of sign-in email counts, and an account makes no difference.
    codes = {
        email: [_auth(client, "magic-link/request", {"email": email}).status_code for _ in range(tries)]
        + [_register(client, email).status_code for _ in range(2)]
        for email, tries in ((known, 3), (unknown, 4))
    }
    assert codes == {known: [202] * 4 + [429], unknown: [202] * 5 + [429]}
    assert _auth(client, "magic-link/request", {"email": _email("other")}).status_code == 202

    sent = owner.execute(
        "SELECT count(*) FROM vc_auth_email_tokens WHERE created_at >= date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'"
    ).fetchone()[0]
    monkeypatch.setenv("VC_BRAIN_AUTH_EMAILS_PER_DAY", str(sent + 1))
    assert _auth(client, "magic-link/request", {"email": _email("last")}).status_code == 202
    assert _auth(client, "magic-link/request", {"email": _email("late")}).status_code == 429


def _run_next_job(org: str) -> str:
    from api.jobs import PostgresJobRepository
    from api.worker import process_evaluation

    jobs = PostgresJobRepository()
    lease = jobs.claim_next(org, "test-worker", lease_seconds=60)
    process_evaluation(lease, jobs)
    return lease.payload["evaluation_id"]


def test_the_saved_thesis_decides_what_is_screened_out(client, owner, workspace):
    owner.execute("UPDATE vc_jobs SET status='cancelled' WHERE id=%s", (workspace.job,))
    url = "/api/v1/organization"
    saved = client.patch(url, json={"thesis_summary": "Stages: Series A"}, headers=workspace.headers)
    assert saved.status_code == 200, saved.text
    assert client.get(url, headers=workspace.headers).json()["thesis_summary"] == "Stages: Series A"

    results = {}
    for stage in ("Series A", "Seed"):
        body = {"intent": "new_company", "founder_name": "Ada", "company_name": f"{stage} {uuid.uuid4().hex}",
                "deck_text": "Deck", "stage": stage, "confirmed_distinct_company": True,
                "external_processing_acknowledged": True}
        accepted = client.post("/api/v1/intake", json=body, headers={**workspace.headers, "Idempotency-Key": uuid.uuid4().hex})
        assert accepted.status_code == 202, accepted.text
        evaluation = _run_next_job(workspace.org)
        results[stage] = owner.execute("SELECT result_json FROM vc_evaluations WHERE id=%s", (evaluation,)).fetchone()[0]
    assert results["Series A"]["assessment_status"] == "unavailable"  # passed the gate; no AI key in tests
    assert results["Seed"]["assessment_status"] == "screened_out"
    assert "series a" in results["Seed"]["screened_out_reason"]


def test_a_checkpoint_records_when_it_was_saved(client, owner, workspace):
    from api.jobs import PostgresJobRepository

    owner.execute("UPDATE vc_jobs SET payload=%s::jsonb WHERE id=%s", (json.dumps({"evaluation_id": workspace.evaluation}), workspace.job))
    jobs = PostgresJobRepository()
    lease = jobs.claim_next(workspace.org, "test-worker", lease_seconds=60)
    for stage, status in (("market_axis", "partial"), ("trust_score", "succeeded"), ("market_axis", "running")):
        jobs.checkpoint(lease, stage, status, {"record": {}})
    stages = jobs.load_evaluation_work(lease)["stages"]
    assert stages["market_axis"]["checkpointed_at"] > stages["trust_score"]["checkpointed_at"]


def test_a_company_can_be_evaluated_again(client, owner, budget, monkeypatch):
    """The second run reads the first one back, exactly as it was saved."""
    from agents import pipeline
    from memory.models import ClaimEvidenceReference, SourceEvidence, TrustClaim
    from utils import openai_client

    def run_pipeline(record, store, **_):
        page = SourceEvidence(source="deck", title="Deck page 4", url="",
                              content="ARR is USD 420,000", provenance="founder_assertion")
        record.source_evidence = [page]
        record.trust_claims = [TrustClaim(
            claim_text="ARR is USD 420,000",
            evidence_references=[ClaimEvidenceReference(page.evidence_id, page.content)],
        )]
        before = store.find_by_name(record.name, record.company_name)
        compared_with.append(before.founder_score.value if before else None)
        record.founder_score.value = 60.0
        record.assessment_status = "succeeded"
        store.upsert(record)

    compared_with = []
    monkeypatch.setattr(pipeline, "run_pipeline", run_pipeline)
    monkeypatch.setattr(openai_client, "_client", object())
    monkeypatch.setenv("VC_BRAIN_EVALUATION_RESERVATION_USD", "0.25")
    for name in ("OPENAI_INPUT_USD_PER_1M", "OPENAI_OUTPUT_USD_PER_1M", "TAVILY_USD_PER_SEARCH"):
        monkeypatch.setenv(f"VC_BRAIN_{name}", "1")
    owner.execute("UPDATE vc_jobs SET status='cancelled' WHERE id=%s", (budget.job,))

    company = f"Tidewell {uuid.uuid4().hex}"
    body = {"intent": "new_company", "founder_name": "Mara", "company_name": company, "deck_text": "Deck",
            "external_processing_acknowledged": True}
    histories = []
    for deck_text in ("Deck", "Deck", "Another deck"):
        body["deck_text"] = deck_text
        accepted = client.post("/api/v1/intake", json=body, headers={**budget.headers, "Idempotency-Key": uuid.uuid4().hex})
        assert accepted.status_code == 202, accepted.text
        evaluation = _run_next_job(budget.org)
        status, detail, result, company_id = owner.execute(
            "SELECT j.status, j.failure_detail, e.result_json, e.company_id FROM vc_evaluations e "
            "JOIN vc_jobs j ON j.payload->>'evaluation_id' = e.id WHERE e.id=%s", (evaluation,),
        ).fetchone()
        assert status == "succeeded", detail
        histories.append(len(result["founder_score"]["history"]))
        body = {**body, "intent": "new_deck_version", "company_id": company_id}
    assert histories == [1, 2, 3]
    assert compared_with == [None, None, 60.0], "the same deck twice is not a trend"

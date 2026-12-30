from __future__ import annotations

import ast
import asyncio
import inspect
from datetime import UTC
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

import api.v1 as versioned_api
from api import memo_revisions
from api.v1 import (
    CompanyNoteCreate,
    CompanyRatingWrite,
    CompanyStagePatch,
    CompanyTaskCreate,
    CompanyTaskPatch,
    DecisionScenarioWrite,
    IcDecisionCreate,
    IntakeRequest,
    InvitationAccept,
    InvitationCreate,
    MetricObservationCreate,
    MetricObservationReview,
    MembershipRoleUpdate,
    TrackedMetricCreate,
    OrganizationDeletionConfirmation,
    OrganizationBudgetUpdate,
    SavedSearchCreate,
    SourcingReviewBatch,
    _decode_cursor,
)


def test_sourcing_review_batch_rejects_overlapping_decisions():
    with pytest.raises(ValidationError):
        SourcingReviewBatch(preview_id="a" * 24, accepted_ids=["s1"], dismissed_ids=["s1"])


def test_sourcing_scan_contract_acknowledges_a_durable_idempotent_job(monkeypatch):
    from fastapi import HTTPException
    from starlette.requests import Request

    payload = versioned_api.SourcingScanRequest(query="climate", sources=["github"])
    identity = SimpleNamespace(organization_id="org-1", user_id="user-1")
    enqueued = []
    monkeypatch.setattr(versioned_api, "_identity", lambda _request: identity)
    monkeypatch.setattr(
        versioned_api.jobs,
        "enqueue_sourcing_preview",
        lambda **kwargs: enqueued.append(kwargs) or {"job_id": "job-1", "replayed": False},
    )
    request = Request({"type": "http", "method": "POST", "path": "/api/v1/scanners/run", "headers": []})
    request.state.role = "member"

    response = versioned_api.run_sourcing_scan(payload, request, "scan-key-001")

    assert response == {"job_id": "job-1", "replayed": False, "status": "queued"}
    assert enqueued == [{
        "organization_id": "org-1", "user_id": "user-1", "idempotency_key": "scan-key-001",
        "query": "climate", "sources": ["github"], "max_results": 8,
    }]
    from api.main import app

    assert "202" in app.openapi()["paths"]["/api/v1/scanners/run"]["post"]["responses"]
    with pytest.raises(HTTPException) as error:
        versioned_api.run_sourcing_scan(payload, request, None)
    assert error.value.status_code == 400

    request.state.role = "viewer"
    with pytest.raises(HTTPException) as viewer_error:
        versioned_api.run_sourcing_scan(payload, request, "scan-key-002")
    assert viewer_error.value.status_code == 403
    assert len(enqueued) == 1


def test_organization_export_is_an_admin_only_idempotent_job(monkeypatch):
    from fastapi import HTTPException
    from starlette.requests import Request

    identity = SimpleNamespace(organization_id="org-1", user_id="user-1")
    monkeypatch.setattr(versioned_api, "_identity", lambda _request: identity)
    monkeypatch.setattr(versioned_api.jobs, "enqueue_organization_export", lambda **kwargs: {
        "job_id": "export-job-1", "replayed": False,
    })
    request = Request({"type": "http", "method": "POST", "path": "/api/v1/organization-exports", "headers": []})
    request.state.role = "member"
    with pytest.raises(HTTPException) as denied:
        versioned_api.enqueue_organization_export(request, "export-key-001")
    assert denied.value.status_code == 403

    request.state.role = "admin"
    response = versioned_api.enqueue_organization_export(request, "export-key-001")
    assert response == {"job_id": "export-job-1", "replayed": False, "status": "queued"}

    request.state.role = "viewer"
    with pytest.raises(HTTPException) as denied_viewer:
        versioned_api.enqueue_organization_export(request, "export-key-001")
    assert denied_viewer.value.status_code == 403


def test_organization_export_status_issues_short_lived_private_link_only_to_admin(monkeypatch):
    from datetime import datetime

    from fastapi import HTTPException
    from starlette.requests import Request

    identity = SimpleNamespace(organization_id="org-1", user_id="user-1")
    monkeypatch.setattr(versioned_api, "_identity", lambda _request: identity)
    monkeypatch.setattr(versioned_api.jobs, "get_status", lambda *_args: {
        "job_id": "export-job-1", "job_type": "organization_export", "status": "succeeded",
        "current_stage": "snapshot", "progress": 1.0, "stages": [], "failure": None,
    })
    monkeypatch.setattr(versioned_api.jobs, "get_organization_export", lambda *_args: {
        "job_id": "export-job-1", "status": "succeeded", "failure": None, "export_id": "export-1",
        "object_key": "tenant-hash/exports/export-job-1/1.zip", "byte_size": 123, "sha256": "a" * 64,
        "expires_at": datetime.now(UTC),
    })

    class Storage:
        def create_download_url(self, object_key, *, expires_seconds):
            assert object_key == "tenant-hash/exports/export-job-1/1.zip"
            assert expires_seconds == 300
            return "https://storage.example/signed"

    monkeypatch.setattr(versioned_api.SupabasePrivateStorage, "from_environment", lambda: Storage())
    request = Request({"type": "http", "method": "GET", "path": "/api/v1/organization-exports/export-job-1", "headers": []})
    request.state.role = "admin"
    result = versioned_api.get_organization_export_status("export-job-1", request)
    assert result["download_url"] == "https://storage.example/signed"
    assert result["expires_in_seconds"] == 300
    assert "object_key" not in result

    request.state.role = "member"
    with pytest.raises(HTTPException) as denied:
        versioned_api.get_organization_export_status("export-job-1", request)
    assert denied.value.status_code == 403


def test_organization_export_job_cancellation_is_admin_only(monkeypatch):
    from fastapi import HTTPException
    from starlette.requests import Request

    identity = SimpleNamespace(organization_id="org-1", user_id="user-1")
    monkeypatch.setattr(versioned_api, "_identity", lambda _request: identity)
    monkeypatch.setattr(versioned_api.jobs, "get_status", lambda *_args: {"job_type": "organization_export", "status": "queued"})
    monkeypatch.setattr(versioned_api.jobs, "cancel", lambda *_args: True)
    request = Request({"type": "http", "method": "DELETE", "path": "/api/v1/jobs/export-job-1", "headers": []})
    request.state.role = "member"
    with pytest.raises(HTTPException) as denied:
        versioned_api.cancel_job("export-job-1", request)
    assert denied.value.status_code == 403

    request.state.role = "admin"
    response = versioned_api.cancel_job("export-job-1", request)
    assert response.status_code == 204


def test_intake_contract_rejects_unexpected_fields_and_blank_names():
    with pytest.raises(ValidationError):
        IntakeRequest(
            founder_name="Founder",
            company_name="Company",
            deck_text="Pitch",
            untrusted_source_url="https://example.com",
        )
    with pytest.raises(ValidationError):
        IntakeRequest(founder_name=" ", company_name="Company", deck_text="Pitch")


def test_intake_contract_requires_company_for_existing_company_intents():
    with pytest.raises(ValidationError):
        IntakeRequest(
            founder_name="Founder",
            company_name="Company",
            deck_text="Pitch",
            external_processing_acknowledged=True,
            intent="reevaluate",
        )


def test_intake_requires_external_provider_processing_acknowledgment():
    valid = IntakeRequest(
        founder_name="Founder",
        company_name="Company",
        deck_text="Pitch",
        external_processing_acknowledged=True,
    )
    assert valid.external_processing_acknowledged is True
    with pytest.raises(ValidationError):
        IntakeRequest(
            founder_name="Founder",
            company_name="Company",
            deck_text="Pitch",
            external_processing_acknowledged=False,
        )


def test_search_cursor_requires_timestamp_with_timezone():
    assert _decode_cursor(None) == (None, None)
    with pytest.raises(HTTPException, match="Invalid search cursor"):
        _decode_cursor("eyJ1cGRhdGVkX2F0IjoiMjAyNi0wMS0wMVQwMDowMDowMCIsImlkIjoiY29tcGFueS0xIn0")


def test_invitation_contract_normalizes_email_and_limits_roles():
    invitation = InvitationCreate(email="  Partner@Fund.com ", role="viewer")
    assert invitation.email == "partner@fund.com"
    with pytest.raises(ValidationError):
        InvitationCreate(email="partner@fund.com", role="admin")
    with pytest.raises(ValidationError):
        InvitationCreate(email="not-an-email", role="member")


def test_invitation_accept_requires_unpredictable_token_shape():
    with pytest.raises(ValidationError):
        InvitationAccept(token="short")
    assert len(InvitationAccept(token="x" * 40).token) == 40


def test_membership_admin_contract_supports_admin_promotion_but_not_unknown_roles():
    role_change = versioned_api.MembershipRoleUpdate(role="admin")
    assert role_change.role == "admin"
    with pytest.raises(ValidationError):
        versioned_api.MembershipRoleUpdate(role="owner")


def test_membership_management_routes_exist_for_recovery_and_revocation():
    from api.main import app

    paths = app.openapi()["paths"]
    assert "get" in paths["/api/v1/invitations"]
    assert "delete" in paths["/api/v1/invitations/{invitation_id}"]
    assert "patch" in paths["/api/v1/members/{user_id}"]
    assert "delete" in paths["/api/v1/members/{user_id}"]


@pytest.mark.parametrize("role", ["member", "viewer"])
def test_membership_management_rejects_non_admin_before_database_access(monkeypatch, role):
    from fastapi import HTTPException
    from starlette.requests import Request

    def no_database(*args, **kwargs):
        raise AssertionError("non-admin request reached the database")

    monkeypatch.setattr(versioned_api, "tenant_connection", no_database)
    request = Request({"type": "http", "method": "DELETE", "path": "/api/v1/members/u2", "headers": []})
    request.state.role = role
    with pytest.raises(HTTPException) as error:
        versioned_api.remove_organization_member("u2", request)
    assert error.value.status_code == 403


@pytest.mark.parametrize(
    ("current_role", "next_role", "active_admins", "should_conflict"),
    [("admin", "viewer", 1, True), ("admin", None, 1, True), ("admin", "member", 2, False), ("member", None, 1, False)],
)
def test_membership_changes_preserve_one_active_admin(current_role, next_role, active_admins, should_conflict):
    from fastapi import HTTPException

    class CountCursor:
        def execute(self, query, params):
            assert "count(*)" in query
            assert params == ("org-1",)

        def fetchone(self):
            return (active_admins,)

    if should_conflict:
        with pytest.raises(HTTPException) as error:
            versioned_api._prevent_last_admin_loss(CountCursor(), "org-1", current_role, next_role)
        assert error.value.status_code == 409
    else:
        versioned_api._prevent_last_admin_loss(CountCursor(), "org-1", current_role, next_role)


def test_provider_budget_is_disabled_by_default_and_requires_caps_to_enable():
    budget = OrganizationBudgetUpdate(daily_limit_usd=0, monthly_limit_usd=0)
    assert budget.spending_enabled is False
    with pytest.raises(ValidationError):
        OrganizationBudgetUpdate(daily_limit_usd=0, monthly_limit_usd=20, spending_enabled=True)
    enabled = OrganizationBudgetUpdate(daily_limit_usd=10, monthly_limit_usd=100, spending_enabled=True)
    assert enabled.spending_enabled is True


def test_organization_budget_exposes_a_bounded_storage_cap():
    budget = OrganizationBudgetUpdate(
        daily_limit_usd=0,
        monthly_limit_usd=0,
        storage_limit_bytes=250 * 1024 * 1024,
    )
    assert budget.storage_limit_bytes == 250 * 1024 * 1024
    with pytest.raises(ValidationError):
        OrganizationBudgetUpdate(daily_limit_usd=0, monthly_limit_usd=0, storage_limit_bytes=-1)


def test_every_mutating_v1_route_has_an_explicit_role_or_invitation_guard():
    source = Path(__file__).resolve().parents[1] / "api" / "v1.py"
    module = ast.parse(source.read_text(encoding="utf-8"))
    functions = {
        node.name: node for node in module.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    route_functions = {}
    for function in functions.values():
        for decorator in function.decorator_list:
            if (
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and isinstance(decorator.func.value, ast.Name)
                and decorator.func.value.id == "router"
                and decorator.func.attr in {"post", "put", "patch", "delete"}
            ):
                route_functions[function.name] = function

    unguarded = []
    for name, function in route_functions.items():
        calls = {
            node.func.id for node in ast.walk(function)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        }
        source_text = ast.unparse(function)
        has_admin_guard = "_role(request)" in source_text and "admin" in source_text and "403" in source_text
        has_invitation_guard = name == "accept_invitation" and "payload.token" in source_text
        if "_require_writer" not in calls and "_require_admin" not in calls and not has_admin_guard and not has_invitation_guard:
            unguarded.append(name)

    assert unguarded == []


def test_every_versioned_route_is_classified_as_reader_writer_admin_or_invitation_access():
    root = Path(__file__).resolve().parents[1]
    unclassified = []
    declared_routes = set()
    router_files = sorted(
        str(path.relative_to(root)) for path in (root / "api" / "routers").glob("*.py")
        if path.name != "__init__.py"
    )
    prefixes = {relative: "/api/v1" for relative in router_files}
    prefixes["api/memo_revisions.py"] = "/api/v1/evaluations"
    for relative_path in (*router_files, "api/memo_revisions.py"):
        module = ast.parse((root / relative_path).read_text(encoding="utf-8"))
        for function in module.body:
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for decorator in function.decorator_list:
                if not (
                    isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Attribute)
                    and isinstance(decorator.func.value, ast.Name)
                    and decorator.func.value.id == "router"
                    and decorator.func.attr in {"get", "post", "put", "patch", "delete"}
                ):
                    continue
                method = decorator.func.attr
                route_path = f"{prefixes[relative_path]}{ast.literal_eval(decorator.args[0])}"
                declared_routes.add((route_path, method.upper()))
                calls = {
                    node.func.id for node in ast.walk(function)
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                }
                source_text = ast.unparse(function)
                has_admin_guard = (
                    "_role(request)" in source_text
                    and "admin" in source_text
                    and "403" in source_text
                )
                if method == "get":
                    classified = "_identity" in calls or "_require_admin" in calls or has_admin_guard
                elif function.name == "accept_invitation":
                    classified = "payload.token" in source_text and "accept" in source_text
                elif function.name == "stripe_webhook":
                    classified = "verify_stripe_webhook_signature" in source_text
                elif function.name in {
                    "create_organization",
                    "register_email_account",
                    "confirm_registration",
                    "resolve_oauth_identity",
                    "login_email_account",
                    "request_magic_link",
                    "verify_magic_link",
                }:
                    classified = "_identity" in calls
                else:
                    classified = (
                        "_require_writer" in calls
                        or "_require_admin" in calls
                        or has_admin_guard
                    )
                if not classified:
                    unclassified.append(f"{relative_path}:{method}:{function.name}")

    from api.main import app

    registered_routes = {
        (path, method.upper())
        for path, operations in app.openapi()["paths"].items()
        if path.startswith("/api/v1/")
        for method in operations
    }
    assert registered_routes == declared_routes
    assert unclassified == []


@pytest.mark.parametrize("role", ["admin", "member"])
def test_writer_guard_allows_admin_and_member(role):
    from api.v1 import _require_writer

    _require_writer(SimpleNamespace(state=SimpleNamespace(role=role)))


def test_writer_guard_rejects_viewer():
    from fastapi import HTTPException

    from api.v1 import _require_writer

    with pytest.raises(HTTPException) as error:
        _require_writer(SimpleNamespace(state=SimpleNamespace(role="viewer")))
    assert error.value.status_code == 403


@pytest.mark.parametrize(
    "route_name,invoke",
    [
        ("sourcing scan", lambda request: versioned_api.run_sourcing_scan(None, request, "valid-key-123")),
        ("signal review", lambda request: versioned_api.review_sourcing_signals(None, request)),
        ("signal promotion", lambda request: versioned_api.promote_sourcing_signal("signal", None, request, None, "valid-key-123")),
        ("text intake", lambda request: versioned_api.submit_intake(None, request, None, "valid-key-123")),
        ("file intake", lambda request: versioned_api.submit_artifact_intake(
            request, None, None, "Founder", "Company", True, idempotency_key="valid-key-123",
        )),
        ("job cancellation", lambda request: versioned_api.cancel_job("job", request)),
        ("job retry", lambda request: versioned_api.retry_job("job", request)),
        ("saved search create", lambda request: versioned_api.create_saved_search(None, request)),
        ("saved search delete", lambda request: versioned_api.delete_saved_search("search", request)),
        ("decision scenario create", lambda request: versioned_api.create_decision_scenario(None, request)),
        ("decision scenario update", lambda request: versioned_api.update_decision_scenario("scenario", None, request)),
        ("decision scenario delete", lambda request: versioned_api.delete_decision_scenario("scenario", request, 1)),
        ("watchlist add", lambda request: versioned_api.add_watchlist_company(None, request)),
        ("watchlist remove", lambda request: versioned_api.remove_watchlist_company("watch", request)),
        ("pipeline stage", lambda request: versioned_api.update_company_stage("company", None, request)),
        ("company note", lambda request: versioned_api.create_company_note("company", None, request, "valid-key-123")),
        ("IC decision", lambda request: versioned_api.create_ic_decision("company", None, request, "valid-key-123")),
        ("company rating", lambda request: versioned_api.write_company_rating("company", None, request)),
        ("diligence task create", lambda request: versioned_api.create_company_task("company", None, request, "valid-key-123")),
        ("diligence task update", lambda request: versioned_api.update_company_task("company", "task", None, request)),
        ("memo revision create", lambda request: memo_revisions.create_memo_revision(
            "evaluation", memo_revisions.MemoRevisionWrite(expected_version=0, content={"markdown": "Memo"}), request,
        )),
    ],
    ids=lambda value: value if isinstance(value, str) else None,
)
def test_viewers_are_denied_by_every_member_writer_route_before_database_access(route_name, invoke, monkeypatch):
    from fastapi import HTTPException

    identity = SimpleNamespace(organization_id="org-1", user_id="viewer-1")
    request = SimpleNamespace(state=SimpleNamespace(role="viewer", identity=identity), headers={})

    def database_access_forbidden(*_args, **_kwargs):
        raise AssertionError(f"{route_name} reached the database before rejecting a viewer")

    monkeypatch.setattr(memo_revisions, "tenant_connection", database_access_forbidden)
    with pytest.raises(HTTPException) as error:
        result = invoke(request)
        if inspect.isawaitable(result):
            asyncio.run(result)
    assert error.value.status_code == 403


@pytest.mark.parametrize("role", ["member", "viewer"])
@pytest.mark.parametrize(
    "endpoint,args",
    [
        (versioned_api.list_organization_invitations, ()),
        (versioned_api.revoke_organization_invitation, ("invitation-a",)),
        (versioned_api.request_organization_deletion, (OrganizationDeletionConfirmation(confirmation="Example Fund"),)),
        (versioned_api.restore_organization, ()),
        (versioned_api.update_organization_member, ("member-a", MembershipRoleUpdate(role="viewer"))),
        (versioned_api.remove_organization_member, ("member-a",)),
        (versioned_api.create_invitation, (InvitationCreate(email="member@example.com", role="member"),)),
        (versioned_api.enqueue_organization_export, ()),
        (versioned_api.get_organization_budget, ()),
        (versioned_api.get_operations_overview, ()),
        (versioned_api.update_organization_budget, (OrganizationBudgetUpdate(daily_limit_usd=0, monthly_limit_usd=0),)),
        (versioned_api.get_slack_integration, ()),
        (versioned_api.set_slack_integration, (None,)),
        (versioned_api.delete_slack_integration, ()),
        (versioned_api.retry_notification, ("notification-a",)),
        (versioned_api.get_organization_export_status, ("export-job",)),
    ],
    ids=lambda value: getattr(value, "__name__", value if isinstance(value, str) else None),
)
def test_admin_only_routes_reject_members_and_viewers_before_database_access(endpoint, args, role):
    from fastapi import HTTPException

    request = SimpleNamespace(state=SimpleNamespace(role=role))
    with pytest.raises(HTTPException) as error:
        endpoint(*args, request)
    assert error.value.status_code == 403


@pytest.mark.parametrize("role", ["admin", "member", "viewer"])
def test_organization_member_directory_is_readable_by_every_role_and_tenant_scoped(monkeypatch, role):
    from contextlib import contextmanager

    identity = SimpleNamespace(organization_id="org-1", user_id=f"{role}-1")
    request = SimpleNamespace(state=SimpleNamespace(role=role))
    monkeypatch.setattr(versioned_api, "_identity", lambda _request: identity)

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_args): return False

        def execute(self, query, params):
            assert "WHERE membership.organization_id = %s" in query
            assert params == ("org-1",)

        def fetchall(self):
            return [("user-1", "Alice", "alice@example.com", "admin")]

    class Connection:
        def cursor(self):
            return Cursor()

    @contextmanager
    def tenant_connection(organization_id, user_id):
        assert (organization_id, user_id) == ("org-1", f"{role}-1")
        yield Connection()

    monkeypatch.setattr(versioned_api, "tenant_connection", tenant_connection)

    assert versioned_api.list_organization_members(request) == {
        "members": [{
            "user_id": "user-1", "display_name": "Alice",
            "email": "alice@example.com", "role": "admin",
        }]
    }


@pytest.mark.parametrize("role", ["admin", "member", "viewer"])
def test_notification_history_is_readable_by_every_role_and_tenant_scoped(monkeypatch, role):
    from contextlib import contextmanager

    identity = SimpleNamespace(organization_id="org-1", user_id=f"{role}-1")
    request = SimpleNamespace(state=SimpleNamespace(role=role))
    monkeypatch.setattr(versioned_api, "_identity", lambda _request: identity)

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_args): return False

        def execute(self, query, params):
            assert "FROM vc_notification_outbox WHERE organization_id = %s" in query
            assert params == ("org-1",)

        def fetchall(self):
            return [("notice-1", "slack_delivery", "failed", 2, "provider_error", None, None)]

    class Connection:
        def cursor(self): return Cursor()

    @contextmanager
    def tenant_connection(organization_id, user_id):
        assert organization_id == "org-1"
        assert user_id == f"{role}-1"
        yield Connection()

    monkeypatch.setattr(versioned_api, "tenant_connection", tenant_connection)

    result = versioned_api.list_notifications(request)

    assert result["notifications"][0]["notification_id"] == "notice-1"


def test_saved_search_contract_bounds_names_queries_and_filters():
    saved = SavedSearchCreate(
        name="Climate · Series A",
        query="battery storage",
        filters={"sector": "Climate", "stage": "Series A"},
    )
    assert saved.filters == {"sector": "Climate", "stage": "Series A"}
    with pytest.raises(ValidationError):
        SavedSearchCreate(name="  ", query="")
    with pytest.raises(ValidationError):
        SavedSearchCreate(name="x" * 121, query="")


def test_decision_scenario_contract_bounds_assumptions_and_companies():
    payload = DecisionScenarioWrite(
        name="  Evidence first  ", assumptions={"team_conviction": 55, "evidence_linkage": 45},
        company_ids=["company-a", "company-b"],
    )
    assert payload.name == "Evidence first"
    assert payload.company_ids == ["company-a", "company-b"]
    with pytest.raises(ValidationError):
        DecisionScenarioWrite(name="  ", assumptions={"weight": 1})
    with pytest.raises(ValidationError):
        DecisionScenarioWrite(name="Scenario", assumptions={}, company_ids=[])
    with pytest.raises(ValidationError):
        DecisionScenarioWrite(name="Scenario", assumptions={"weight": float("inf")})
    with pytest.raises(ValidationError):
        DecisionScenarioWrite(name="Scenario", assumptions={"weight": 1}, company_ids=["x", "x"])


def test_saved_search_delete_is_limited_to_creator_or_admin(monkeypatch):
    from contextlib import contextmanager

    from fastapi import HTTPException

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def execute(self, query, params):
            self.query, self.params = query, params
        def fetchone(self): return None

    cursor = Cursor()
    class Connection:
        def cursor(self): return cursor

    @contextmanager
    def connection(*_args):
        yield Connection()

    monkeypatch.setattr(versioned_api, "tenant_connection", connection)
    request = SimpleNamespace(
        state=SimpleNamespace(identity=SimpleNamespace(organization_id="org", user_id="other"), role="member")
    )
    with pytest.raises(HTTPException) as error:
        versioned_api.delete_saved_search("search-id", request)
    assert error.value.status_code == 404
    assert "created_by = %s OR %s = 'admin'" in cursor.query
    assert cursor.params == ("org", "search-id", "other", "member")
    with pytest.raises(ValidationError):
        SavedSearchCreate(name="oversized filters", query="", filters={"k" * 81: "v"})


def test_company_note_contract_trims_and_rejects_blank_or_oversized_content():
    note = CompanyNoteCreate(body="  Partner intro next week  ")
    assert note.body == "Partner intro next week"
    with pytest.raises(ValidationError):
        CompanyNoteCreate(body="  \n  ")
    with pytest.raises(ValidationError):
        CompanyNoteCreate(body="n" * 10001)


def test_tracked_metric_contracts_bound_and_normalize_evidence_linked_observations():
    metric = TrackedMetricCreate(
        name="  Monthly active users ", unit=" users ",
        threshold_direction="above", threshold_value="100.25000000",
    )
    assert metric.name == "Monthly active users"
    assert metric.unit == "users"
    assert str(metric.threshold_value) == "100.25000000"

    observation = MetricObservationCreate(
        value="101.5", observed_on="2026-11-17", evidence_id="evidence-1",
        supporting_excerpt="The company reports 101.5 active users.",
    )
    assert observation.observed_on.isoformat() == "2026-11-17"
    assert observation.supporting_excerpt.startswith("The company reports")
    assert MetricObservationReview(status="accepted", note="  checked  ").status == "accepted"


@pytest.mark.parametrize("value", ["NaN", "Infinity", "1.000000001"])
def test_tracked_metric_contracts_reject_non_finite_and_over_precision_values(value):
    with pytest.raises(ValidationError):
        TrackedMetricCreate(
            name="Revenue", unit="USD", threshold_direction="above", threshold_value=value,
        )
    with pytest.raises(ValidationError):
        MetricObservationCreate(
            value=value, observed_on="2026-11-17", evidence_id="evidence-1",
            supporting_excerpt="Revenue was 1.",
        )


def test_metric_observation_numeric_excerpt_matching_is_exact():
    from decimal import Decimal

    assert versioned_api._excerpt_contains_numeric_value(Decimal("1000"), "Revenue: 1,000 units") is True
    assert versioned_api._excerpt_contains_numeric_value(Decimal("10"), "Revenue: 10.5 units") is False


def test_ic_decision_contract_requires_explicit_outcome_and_human_rationale():
    decision = IcDecisionCreate(outcome="continue_diligence", rationale="  Verify customer references  ")
    assert decision.rationale == "Verify customer references"
    with pytest.raises(ValidationError):
        IcDecisionCreate(outcome="model_recommends_invest", rationale="Unsupported outcome")
    with pytest.raises(ValidationError):
        IcDecisionCreate(outcome="pass", rationale=" \n ")


def test_company_task_contract_normalizes_content_and_requires_timezone():
    task = CompanyTaskCreate(
        title="  Confirm buyer references  ",
        description="Call the three named customers.",
        due_at="2026-11-20T15:00:00+05:30",
    )
    assert task.title == "Confirm buyer references"
    assert task.due_at is not None and task.due_at.utcoffset() is not None
    with pytest.raises(ValidationError):
        CompanyTaskCreate(title=" \n ")
    with pytest.raises(ValidationError):
        CompanyTaskCreate(title="Reference checks", due_at="2026-11-20T15:00:00")


def test_company_task_patch_requires_version_and_valid_changes():
    patch = CompanyTaskPatch(expected_version=3, status="blocked", due_at=None)
    assert patch.expected_version == 3
    assert patch.model_dump(exclude={"expected_version"}, exclude_unset=True) == {
        "status": "blocked", "due_at": None,
    }
    with pytest.raises(ValidationError):
        CompanyTaskPatch(expected_version=0, status="done")
    with pytest.raises(ValidationError):
        CompanyTaskPatch(expected_version=1)
    with pytest.raises(ValidationError):
        CompanyTaskPatch(expected_version=1, title=None)
    with pytest.raises(ValidationError):
        CompanyTaskPatch(expected_version=1, status=None)


def test_company_rating_contract_bounds_scores_and_requires_expected_version():
    rating = CompanyRatingWrite(expected_version=2, score=5, rationale="  Strong design partner pull  ")
    assert rating.rationale == "Strong design partner pull"
    assert rating.score == 5
    with pytest.raises(ValidationError):
        CompanyRatingWrite(expected_version=-1, score=4)
    with pytest.raises(ValidationError):
        CompanyRatingWrite(expected_version=0, score=0)
    with pytest.raises(ValidationError):
        CompanyRatingWrite(expected_version=0, score=6)
    with pytest.raises(ValidationError):
        CompanyRatingWrite(expected_version=0, score=3, extra="not accepted")


def test_pipeline_stage_contract_is_separate_and_can_be_cleared():
    stage = CompanyStagePatch(expected_version=4, pipeline_stage="  diligence  ")
    assert stage.pipeline_stage == "diligence"
    assert CompanyStagePatch(expected_version=4, pipeline_stage=None).pipeline_stage is None
    with pytest.raises(ValidationError):
        CompanyStagePatch(expected_version=4)
    with pytest.raises(ValidationError):
        CompanyStagePatch(expected_version=0, pipeline_stage="sourcing")


def test_pipeline_stage_endpoint_uses_pipeline_stage_column_and_expected_version(monkeypatch):
    class FakeCursor:
        def __init__(self):
            self.calls = []
            self.last_query = ""

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def execute(self, query, params=()):
            self.last_query = query
            self.calls.append((query, params))

        def fetchone(self):
            return (2,) if "RETURNING version" in self.last_query else None

    class FakeConnection:
        def __init__(self):
            self.fake_cursor = FakeCursor()

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def cursor(self):
            return self.fake_cursor

    connection = FakeConnection()
    monkeypatch.setattr(versioned_api, "tenant_connection", lambda *_args: connection)
    request = SimpleNamespace(
        state=SimpleNamespace(
            role="member",
            identity=SimpleNamespace(organization_id="org-1", user_id="user-1"),
        )
    )
    result = versioned_api.update_company_stage(
        "company-1",
        CompanyStagePatch(expected_version=1, pipeline_stage="diligence"),
        request,
    )
    assert connection.fake_cursor.calls[0][1] == ("diligence", "org-1", "company-1", 1)
    assert result == {"company": {"company_id": "company-1", "pipeline_stage": "diligence", "version": 2}}


def test_organization_context_is_resolved_by_api_and_returns_actual_membership_role(monkeypatch):
    from fastapi import HTTPException
    from starlette.requests import Request

    organizations = [
        {"id": "org-a", "name": "Fund A", "deleted_at": None, "purge_after": None, "deletion_status": "active", "role": "admin"},
        {"id": "org-b", "name": "Fund B", "deleted_at": None, "purge_after": None, "deletion_status": "active", "role": "viewer"},
    ]
    monkeypatch.setattr(versioned_api, "list_user_organizations", lambda _identity: organizations)
    request = Request({"type": "http", "method": "GET", "path": "/api/v1/organizations", "headers": []})
    request.state.identity = SimpleNamespace(user_id="user:test@example.test", email="test@example.test")

    with pytest.raises(HTTPException) as required:
        versioned_api.get_organization_context(request, None)
    assert required.value.status_code == 409
    assert required.value.detail == {"error": "organization_required", "organizations": [
        {"id": "org-a", "name": "Fund A"}, {"id": "org-b", "name": "Fund B"},
    ]}

    selected = versioned_api.get_organization_context(request, "org-b")
    assert selected["role"] == "viewer"
    assert selected["organization"]["id"] == "org-b"
    assert [item["id"] for item in selected["organizations"]] == ["org-a", "org-b"]

    with pytest.raises(HTTPException) as denied:
        versioned_api.get_organization_context(request, "org-c")
    assert denied.value.status_code == 403

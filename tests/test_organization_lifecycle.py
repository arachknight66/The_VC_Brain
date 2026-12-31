from __future__ import annotations

from pathlib import Path
from contextlib import contextmanager
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).resolve().parents[1]


def test_organization_lifecycle_contract_and_retention_fields_exist():
    source = (ROOT / "api" / "routers" / "organizations.py").read_text(encoding="utf-8")
    migration = (ROOT / "migrations" / "postgres" / "0030_organization_deletion_lifecycle.sql").read_text(encoding="utf-8")

    assert '@router.get("/organization")' in source
    assert '@router.delete("/organization")' in source
    assert '@router.post("/organization/restore")' in source
    assert "purge_after" in migration
    assert "deletion_status" in migration
    assert "interval '7 days'" in source
    assert '"purge_job"' in source
    assert '"failure_detail": row[11]' in source


def test_deleted_organization_is_not_an_active_membership():
    source = (ROOT / "api" / "database.py").read_text(encoding="utf-8")
    assert "JOIN vc_organizations AS organization" in source
    assert "organization.deleted_at" in source
    assert 'return "deletion_pending"' in source


def test_purge_worker_is_scheduled_and_removes_tenant_storage_before_records():
    jobs = (ROOT / "api" / "jobs.py").read_text(encoding="utf-8")
    worker = (ROOT / "api" / "worker.py").read_text(encoding="utf-8")
    assert "organization_deletion_purge" in jobs
    assert "process_organization_deletion_purge" in worker
    assert worker.index("storage.delete_if_exists") < worker.index("DELETE FROM vc_organizations")


def test_identity_middleware_allows_only_recovery_lifecycle_paths_past_tombstone_gate():
    source = (ROOT / "api" / "main.py").read_text(encoding="utf-8")
    assert '"/api/v1/organization", "/api/v1/organization/restore"' in source


def test_membership_status_reports_tombstone_without_granting_business_access(monkeypatch):
    import api.database as database

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def execute(self, *_args): return None
        def fetchone(self): return ("admin", "admin@example.test", "2026-11-16T00:00:00+00:00")

    class Connection:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def cursor(self): return Cursor()

    @contextmanager
    def tenant_connection(*_args):
        yield Connection()

    monkeypatch.setattr(database, "tenant_connection", tenant_connection)
    identity = SimpleNamespace(organization_id="org-1", user_id="user-1", role="admin", email="admin@example.test")

    assert database.current_membership(identity) == "deletion_pending"


def test_current_membership_role_is_derived_from_database_not_assertion(monkeypatch):
    import api.database as database

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def execute(self, *_args): return None
        def fetchone(self): return ("viewer", "admin@example.test", None)

    class Connection:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def cursor(self): return Cursor()

    @contextmanager
    def tenant_connection(*_args):
        yield Connection()

    monkeypatch.setattr(database, "tenant_connection", tenant_connection)
    identity = SimpleNamespace(organization_id="org-1", user_id="user-1", role="admin", email="admin@example.test")

    assert database.current_membership(identity) == "viewer"


def test_organization_status_exposes_purge_failure_and_retry_state(monkeypatch):
    import api.v1 as versioned_api
    from datetime import UTC, datetime
    from types import SimpleNamespace

    deadline = datetime(2026, 11, 23, tzinfo=UTC)

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def execute(self, *_args): return None
        def fetchone(self):
            return (
                "Example Fund", datetime(2026, 11, 16, tzinfo=UTC), deadline, "pending",
                "admin", "admin@example.test", "purge-job", "queued", deadline, 2,
                "storage_unavailable", "Private storage is unavailable; cleanup will retry.", "",
            )

    class Connection:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def cursor(self): return Cursor()

    @contextmanager
    def tenant_connection(*_args):
        yield Connection()

    monkeypatch.setattr(versioned_api, "tenant_connection", tenant_connection)
    monkeypatch.setattr(versioned_api, "_identity", lambda _request: SimpleNamespace(
        organization_id="org-1", user_id="user-1", email="admin@example.test", role="member",
    ))
    request = SimpleNamespace(state=SimpleNamespace(role="admin"))

    response = versioned_api.get_organization_lifecycle(request)

    assert response["purge_job"] == {
        "job_id": "purge-job", "status": "queued", "available_at": deadline,
        "attempt_count": 2, "failure_code": "storage_unavailable",
        "failure_detail": "Private storage is unavailable; cleanup will retry.",
    }


@pytest.mark.parametrize("action", ["delete", "restore"])
def test_lifecycle_admin_actions_use_database_role_when_assertion_is_member(monkeypatch, action):
    import api.v1 as versioned_api
    from datetime import UTC, datetime
    from types import SimpleNamespace
    from fastapi import Request

    now = datetime(2026, 11, 17, tzinfo=UTC)
    deadline = datetime(2026, 11, 24, tzinfo=UTC)

    class Cursor:
        def __init__(self): self.fetches = 0
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def execute(self, query, _params=()): self.query = query
        def fetchone(self):
            self.fetches += 1
            if action == "delete":
                if self.fetches == 1: return ("Example Fund", None, None, "admin", "admin@example.test")
                if self.fetches == 2: return (now, deadline)
                return ("purge-job",)
            if self.fetches == 1: return (now, deadline, "pending", "admin", "admin@example.test")
            if self.fetches == 2: return (None, None)
            return None

    class Connection:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def cursor(self): return Cursor()

    @contextmanager
    def tenant_connection(*_args):
        yield Connection()

    monkeypatch.setattr(versioned_api, "tenant_connection", tenant_connection)
    identity = SimpleNamespace(organization_id="org-1", user_id="user-1", email="admin@example.test", role="member")
    request = Request({"type": "http", "method": "DELETE" if action == "delete" else "POST", "path": "/api/v1/organization", "headers": []})
    request.state.identity = identity
    request.state.role = "admin"

    if action == "delete":
        result = versioned_api.request_organization_deletion(
            versioned_api.OrganizationDeletionConfirmation(confirmation="Example Fund"), request,
        )
        assert result["deletion_status"] == "pending"
    else:
        result = versioned_api.restore_organization(request)
        assert result["deletion_status"] == "active"


def test_purge_deletes_private_namespace_before_cascading_database_rows(monkeypatch):
    import api.private_storage as private_storage
    import api.worker as worker

    actions = []

    class Cursor:
        rowcount = 1
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def execute(self, query, _params=()):
            if "SELECT deletion_status" in query:
                self.row = ("pending", None, True)
            elif "DELETE FROM vc_organizations" in query:
                actions.append("database-cascade")
        def fetchone(self): return getattr(self, "row", None)

    class Connection:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def cursor(self): return Cursor()

    @contextmanager
    def tenant_connection(*_args):
        yield Connection()

    class Storage:
        @classmethod
        def from_environment(cls): return cls()
        def list_objects(self, *, prefix):
            assert prefix.endswith("/")
            return [{"object_key": f"{prefix}decks/original.pdf"}, {"object_key": f"{prefix}exports/data.zip"}]
        def delete_if_exists(self, key): actions.append(f"delete:{key}")

    class Jobs:
        def retry_later(self, *_args, **_kwargs): raise AssertionError("unexpected retry")
        def finish(self, *_args, **_kwargs): raise AssertionError("unexpected finish")

    monkeypatch.setattr(worker, "tenant_connection", tenant_connection)
    monkeypatch.setattr(private_storage.SupabasePrivateStorage, "from_environment", Storage.from_environment)
    monkeypatch.setattr(worker, "_heartbeat_loop", lambda *_args: None)
    lease = SimpleNamespace(organization_id="org-1", job_id="job-1", job_type="organization_deletion_purge")

    worker.process_organization_deletion_purge(lease, Jobs())

    assert actions[-1] == "database-cascade"
    assert actions[:2] == [
        "delete:"
        + __import__("hashlib").sha256(b"org-1").hexdigest()[:24]
        + "/decks/original.pdf",
        "delete:"
        + __import__("hashlib").sha256(b"org-1").hexdigest()[:24]
        + "/exports/data.zip",
    ]

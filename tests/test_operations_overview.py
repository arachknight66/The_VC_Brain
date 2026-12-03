from __future__ import annotations

from types import SimpleNamespace

import pytest

import api.v1 as v1
import api.operations as operations


def _request(role: str):
    return SimpleNamespace(state=SimpleNamespace(
        role=role,
        identity=SimpleNamespace(organization_id="org-1", user_id="user-1"),
    ))


def test_admin_can_read_only_their_organization_operations_overview(monkeypatch):
    overview = {
        "queue": {"queued": 2, "running": 1, "awaiting_review": 1, "failed_last_7d": 3, "oldest_queued_seconds": 42},
        "provider_usage_30d": {"settled_usd": 4.25},
        "provider_usage_outstanding": {"reserved_usd": 0.8},
        "provider_reviews_pending": 1,
        "storage": {"used_bytes": 1024, "reserved_bytes": 256, "limit_bytes": 4096},
    }
    seen = []
    monkeypatch.setattr(v1, "organization_operations_overview", lambda org, user: seen.append((org, user)) or overview)

    assert v1.get_operations_overview(_request("admin")) == overview
    assert seen == [("org-1", "user-1")]


def test_non_admin_cannot_read_operations_overview(monkeypatch):
    monkeypatch.setattr(v1, "organization_operations_overview", lambda *_args: pytest.fail("non-admin queried operations data"))

    with pytest.raises(v1.HTTPException) as error:
        v1.get_operations_overview(_request("member"))

    assert error.value.status_code == 403


def test_organization_overview_does_not_read_platform_operator_tables(monkeypatch):
    statements = []

    class Cursor:
        def __init__(self):
            self.result = None

        def __enter__(self): return self
        def __exit__(self, *_args): return None

        def execute(self, query, params):
            statements.append((query, params))
            if "FROM vc_jobs" in query:
                self.result = (0, 0, 0, 0, 0) if "FILTER" in query else (0,)
            elif "FROM vc_usage_reservations" in query:
                self.result = (0, 0)
            elif "vc_semantic_embedding_usage_summary" in query:
                self.result = (0.75, 0.4, 2)
            else:
                self.result = (0, 0, 0, None)

        def fetchone(self): return self.result

    class Connection:
        def cursor(self): return Cursor()

    from contextlib import contextmanager

    @contextmanager
    def tenant_connection(organization_id, user_id):
        assert (organization_id, user_id) == ("org-1", "user-1")
        yield Connection()

    monkeypatch.setattr(operations, "tenant_connection", tenant_connection)
    operations.organization_operations_overview("org-1", "user-1")

    assert len(statements) == 5
    assert all("vc_platform_budget" not in query and "vc_platform_usage_reservations" not in query
               for query, _ in statements)
    assert all("org-1" in params for _, params in statements)
    assert "vc_semantic_embedding_usage_summary" in statements[2][0]
    assert "status='awaiting_review'" in statements[3][0]
    usage_query = " ".join(statements[1][0].lower().split())
    assert "when reserved_at >= now()-interval '30 days' then coalesce(settled_usd,0)" in usage_query
    assert "when settled_usd is null then estimated_usd" in usage_query
    assert "where organization_id=%s and reserved_at >=" not in usage_query
    assert "created_at >= now()-interval '30 days'" not in statements[3][0]


def test_organization_overview_includes_tenant_semantic_embedding_spend(monkeypatch):
    from contextlib import contextmanager

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def execute(self, query, _params=()):
            if "FROM vc_jobs" in query:
                self.result = (0, 0, 0, 0, 0) if "FILTER" in query else (2,)
            elif "FROM vc_usage_reservations" in query:
                self.result = (1.25, 0.5)
            elif "vc_semantic_embedding_usage_summary" in query:
                self.result = (0.75, 0.4, 2)
            else:
                self.result = (0, 0, 0, "now")
        def fetchone(self): return self.result

    class Connection:
        def cursor(self): return Cursor()

    @contextmanager
    def tenant_connection(_organization_id, _user_id):
        yield Connection()

    monkeypatch.setattr(operations, "tenant_connection", tenant_connection)
    overview = operations.organization_operations_overview("org-1", "user-1")

    assert overview["provider_usage_30d"] == {"settled_usd": 2.0}
    assert overview["provider_usage_outstanding"] == {"reserved_usd": 0.9}
    assert overview["provider_reviews_pending"] == 2

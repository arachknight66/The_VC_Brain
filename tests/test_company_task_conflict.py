from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import api.v1 as api


def test_task_conflict_includes_current_version_snapshot_for_explicit_resolution(monkeypatch):
    now = datetime.now(UTC)
    latest_task_row = (
        "task-1", "company-1", "Latest title", "Latest saved context", "in_progress",
        None, None, None, None, 2, "member-1", "member-2", now, now, None,
    )

    class Cursor:
        def __init__(self):
            self.rows = iter([None, (2,), latest_task_row])
            self.queries = []

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, query, params=None):
            self.queries.append((query, params))

        def fetchone(self):
            return next(self.rows)

    cursor = Cursor()

    class Connection:
        def cursor(self):
            return cursor

    identity = SimpleNamespace(organization_id="org-1", user_id="member-1")
    monkeypatch.setattr(api, "_identity", lambda _request: identity)

    @contextmanager
    def tenant_connection(organization_id, user_id):
        assert (organization_id, user_id) == ("org-1", "member-1")
        yield Connection()

    monkeypatch.setattr(api, "tenant_connection", tenant_connection)
    request = SimpleNamespace(state=SimpleNamespace(role="member"))
    payload = api.CompanyTaskPatch(expected_version=1, title="My unsaved title")

    with pytest.raises(HTTPException) as caught:
        api.update_company_task("company-1", "task-1", payload, request)

    assert caught.value.status_code == 409
    assert caught.value.detail["current_version"] == 2
    assert caught.value.detail["current_task"] == {
        "task_id": "task-1", "company_id": "company-1", "title": "Latest title",
        "description": "Latest saved context", "status": "in_progress", "assigned_to": None,
        "assignee_name": None, "assignee_email": None, "due_at": None, "version": 2,
        "created_by": "member-1", "updated_by": "member-2", "created_at": now,
        "updated_at": now, "completed_at": None,
    }
    assert not any("INSERT INTO vc_audit_events" in query for query, _ in cursor.queries)

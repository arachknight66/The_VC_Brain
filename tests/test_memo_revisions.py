from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from api.memo_revisions import (
    MemoRevisionWrite,
    create_memo_revision,
    list_memo_revisions,
)


class FakeCursor:
    def __init__(self, current_version: int):
        self.current_version = current_version
        self.fetchone_calls = 0
        self.statements: list[tuple[str, tuple]] = []

    def execute(self, query: str, params: tuple = ()) -> None:
        self.statements.append((query, params))

    def fetchone(self):
        self.fetchone_calls += 1
        if self.fetchone_calls == 1:
            return ("evaluation-1",)
        if self.fetchone_calls == 3:
            return (datetime.now(UTC),)
        return (self.current_version,)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None


class FakeConnection:
    def __init__(self, current_version: int):
        self.cursor_instance = FakeCursor(current_version)

    def cursor(self):
        return self.cursor_instance


def request(role: str = "member"):
    return SimpleNamespace(
        state=SimpleNamespace(
            identity=SimpleNamespace(organization_id="org-1", user_id="user-1"),
            role=role,
        )
    )


def test_memo_revision_requires_bounded_nonblank_markdown():
    assert MemoRevisionWrite(expected_version=0, content={"markdown": "  Thesis  "}).content == {"markdown": "Thesis"}
    with pytest.raises(ValidationError):
        MemoRevisionWrite(expected_version=0, content={"markdown": "  "})
    with pytest.raises(ValidationError):
        MemoRevisionWrite(expected_version=0, content={"markdown": "x" * 30001})
    with pytest.raises(ValidationError):
        MemoRevisionWrite(expected_version=0, content={"markdown": "ok", "decision": "invest"})


def test_memo_revision_conflict_keeps_writer_from_overwriting_newer_version(monkeypatch):
    connection = FakeConnection(current_version=3)

    @contextmanager
    def fake_tenant_connection(*_args):
        yield connection

    monkeypatch.setattr("api.memo_revisions.tenant_connection", fake_tenant_connection)
    payload = MemoRevisionWrite(expected_version=2, content={"markdown": "My draft"})

    with pytest.raises(HTTPException) as caught:
        create_memo_revision("evaluation-1", payload, request())

    assert caught.value.status_code == 409
    assert caught.value.detail["current_version"] == 3
    assert not any("INSERT INTO vc_memo_revisions" in sql for sql, _ in connection.cursor_instance.statements)


@pytest.mark.parametrize("role", ["admin", "member"])
def test_memo_revision_allows_writer_to_append_only_next_version(monkeypatch, role):
    connection = FakeConnection(current_version=4)
    tenant_arguments = []

    @contextmanager
    def fake_tenant_connection(*args):
        tenant_arguments.append(args)
        yield connection

    monkeypatch.setattr("api.memo_revisions.tenant_connection", fake_tenant_connection)
    payload = MemoRevisionWrite(expected_version=4, content={"markdown": "Updated thesis"})

    result = create_memo_revision("evaluation-1", payload, request(role))

    assert result["version"] == 5
    assert result["content"] == {"markdown": "Updated thesis"}
    assert any("INSERT INTO vc_memo_revisions" in sql for sql, _ in connection.cursor_instance.statements)
    assert any("INSERT INTO vc_audit_events" in sql for sql, _ in connection.cursor_instance.statements)
    assert tenant_arguments == [("org-1", "user-1")]


def test_memo_revision_rejects_viewer_before_opening_database(monkeypatch):
    def database_must_not_open(*_args):
        raise AssertionError("viewer requests must be rejected before database access")

    monkeypatch.setattr("api.memo_revisions.tenant_connection", database_must_not_open)
    payload = MemoRevisionWrite(expected_version=0, content={"markdown": "My draft"})

    with pytest.raises(HTTPException) as caught:
        create_memo_revision("evaluation-1", payload, request("viewer"))

    assert caught.value.status_code == 403


@pytest.mark.parametrize("role", ["admin", "member", "viewer"])
def test_memo_history_is_readable_by_all_organization_roles(role, monkeypatch):
    class ReadCursor:
        def __init__(self):
            self.statements = []
            self.fetchone_calls = 0

        def execute(self, query, params=()):
            self.statements.append((query, params))

        def fetchone(self):
            self.fetchone_calls += 1
            return ("evaluation-1",)

        def fetchall(self):
            return [("revision-1", 1, {"markdown": "Reviewed thesis"}, "former-user",
                     datetime(2026, 1, 1, tzinfo=UTC))]

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    class ReadConnection:
        def __init__(self):
            self.cursor_instance = ReadCursor()

        def cursor(self):
            return self.cursor_instance

    connection = ReadConnection()

    @contextmanager
    def fake_tenant_connection(organization_id, user_id):
        assert (organization_id, user_id) == ("org-1", "user-1")
        yield connection

    monkeypatch.setattr("api.memo_revisions.tenant_connection", fake_tenant_connection)
    result = list_memo_revisions("evaluation-1", request(role))

    assert result["latest_version"] == 1
    assert result["revisions"][0]["author_id"] == "former-user"
    assert len(connection.cursor_instance.statements) == 2
    assert connection.cursor_instance.statements[0][1] == ("org-1", "evaluation-1")
    assert connection.cursor_instance.statements[1][1] == ("org-1", "evaluation-1")


def test_memo_history_for_another_tenant_evaluation_is_not_found(monkeypatch):
    class MissingEvaluationCursor:
        def __init__(self):
            self.statements = []

        def execute(self, query, params=()):
            self.statements.append((query, params))

        def fetchone(self):
            return None

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    cursor = MissingEvaluationCursor()

    class Connection:
        def cursor(self):
            return cursor

    @contextmanager
    def fake_tenant_connection(*_args):
        yield Connection()

    monkeypatch.setattr("api.memo_revisions.tenant_connection", fake_tenant_connection)
    with pytest.raises(HTTPException) as caught:
        list_memo_revisions("other-tenant-evaluation", request("viewer"))

    assert caught.value.status_code == 404
    assert len(cursor.statements) == 1
    assert cursor.statements[0][1] == ("org-1", "other-tenant-evaluation")


def test_memo_history_does_not_join_user_rows_hidden_by_user_self_rls():
    from pathlib import Path

    source = Path(__file__).resolve().parents[1] / "api" / "memo_revisions.py"
    api_source = source.read_text(encoding="utf-8")
    assert "JOIN vc_users" not in api_source
    assert '"author_id": row[3]' in api_source


def test_membership_removal_cannot_delete_immutable_memo_history():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    migration = root / "migrations" / "postgres" / "0018_preserve_memo_authorship.sql"
    assert migration.exists()
    sql = migration.read_text(encoding="utf-8")
    assert "DROP CONSTRAINT IF EXISTS vc_memo_revisions_organization_id_author_user_id_fkey" in sql

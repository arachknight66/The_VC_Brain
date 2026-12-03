from __future__ import annotations

import json

import pytest

import api.jobs as jobs_module
from api.jobs import IdempotencyConflictError, PostgresJobRepository


class Cursor:
    def __init__(self, existing=None):
        self.existing = existing
        self.calls = []
        self._fetchone_calls = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def execute(self, query, params=()):
        self.calls.append((query, params))

    def fetchone(self):
        self._fetchone_calls += 1
        return self.existing if self._fetchone_calls == 1 else (0,)


class Connection:
    def __init__(self, cursor):
        self.cursor_instance = cursor

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def cursor(self):
        return self.cursor_instance


def test_sourcing_job_is_queued_with_idempotency_fingerprint_and_stage(monkeypatch):
    cursor = Cursor()
    monkeypatch.setattr(jobs_module, "tenant_connection", lambda *_args: Connection(cursor))
    result = PostgresJobRepository().enqueue_sourcing_preview(
        organization_id="org-1", user_id="user-1", idempotency_key="scan-key-001",
        query="  climate storage ", sources=["github", "linkedin", "linkedin"], max_results=8,
    )
    assert result["replayed"] is False
    assert len(result["job_id"]) == 36
    job_insert = next(call for call in cursor.calls if "INSERT INTO vc_jobs" in call[0])
    assert "'sourcing_preview',%s,'queued'" in job_insert[0]
    payload = json.loads(job_insert[1][3])
    assert payload["query"] == "climate storage"
    assert payload["sources"] == ["github", "linkedin"]
    assert payload["max_results"] == 8
    assert payload["request_fingerprint"]
    assert any("stage_key" in query and "'sources'" in query for query, _ in cursor.calls)
    assert any("'queued'" in query and "vc_job_events" in query for query, _ in cursor.calls)


def test_sourcing_job_replays_same_key_and_rejects_changed_request(monkeypatch):
    fingerprint = "frozen-fingerprint"
    cursor = Cursor(existing=("existing-job", "sourcing_preview", {"request_fingerprint": fingerprint}))
    monkeypatch.setattr(jobs_module, "tenant_connection", lambda *_args: Connection(cursor))
    repository = PostgresJobRepository()
    monkeypatch.setattr(jobs_module.hashlib, "sha256", lambda *_args: type("Hash", (), {"hexdigest": lambda self: fingerprint})())
    replayed = repository.enqueue_sourcing_preview(
        organization_id="org-1", user_id="user-1", idempotency_key="scan-key-002",
        query="climate", sources=["github"], max_results=8,
    )
    assert replayed == {"job_id": "existing-job", "replayed": True}

    cursor = Cursor(existing=("existing-job", "sourcing_preview", {"request_fingerprint": "different"}))
    monkeypatch.setattr(jobs_module, "tenant_connection", lambda *_args: Connection(cursor))
    with pytest.raises(IdempotencyConflictError):
        repository.enqueue_sourcing_preview(
            organization_id="org-1", user_id="user-1", idempotency_key="scan-key-002",
            query="climate", sources=["github"], max_results=8,
        )

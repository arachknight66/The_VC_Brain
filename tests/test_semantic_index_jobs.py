from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

import api.jobs as jobs_module
from api.jobs import IdempotencyConflictError, JobLease, JobNotFoundError, PostgresJobRepository


def test_semantic_index_enqueue_verifies_tenant_source_and_persists_idempotent_job(monkeypatch):
    calls = []

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def execute(self, query, params=()):
            calls.append((query, params))
            self.query = query
        def fetchone(self):
            if "SELECT id, job_type, payload, created_by FROM vc_jobs" in self.query:
                return None
            if "FROM vc_companies WHERE organization_id=%s AND id=%s" in self.query:
                return ("company-1",)
            if "count(*)" in self.query:
                return (0,)
            return None

    class Connection:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def cursor(self): return Cursor()

    @contextmanager
    def tenant_connection(*_args):
        yield Connection()

    monkeypatch.setattr(jobs_module, "tenant_connection", tenant_connection)
    result = PostgresJobRepository().enqueue_semantic_index(
        organization_id="org-1", user_id="member-1", idempotency_key="semantic-index-001",
        entity_type="company", entity_id="company-1", company_id="company-1",
    )

    assert result["replayed"] is False
    queries = [query for query, _ in calls]
    assert any("organization_id=%s AND id=%s" in query and "vc_companies" in query for query in queries)
    assert any("INSERT INTO vc_jobs" in query and "semantic_index" in query for query in queries)
    assert any("INSERT INTO vc_job_stages" in query and "embedding" in query for query in queries)
    assert any("queued semantic index" in query for query in queries)


def test_semantic_index_idempotency_is_bound_to_same_actor_and_payload(monkeypatch):
    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def execute(self, query, _params=()): self.query = query
        def fetchone(self):
            if "SELECT id, job_type, payload, created_by FROM vc_jobs" in self.query:
                return ("job-existing", "semantic_index", {"entity_type": "company", "entity_id": "company-1", "company_id": "company-1", "request_fingerprint": "different"}, "member-2")
            raise AssertionError("idempotent conflict must stop before source lookup")

    class Connection:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def cursor(self): return Cursor()

    @contextmanager
    def tenant_connection(*_args):
        yield Connection()

    monkeypatch.setattr(jobs_module, "tenant_connection", tenant_connection)
    with pytest.raises(IdempotencyConflictError):
        PostgresJobRepository().enqueue_semantic_index(
            organization_id="org-1", user_id="member-1", idempotency_key="semantic-index-001",
            entity_type="company", entity_id="company-1", company_id="company-1",
        )


def test_semantic_index_evaluation_must_belong_to_selected_company(monkeypatch):
    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def execute(self, query, _params=()): self.query = query
        def fetchone(self):
            if "SELECT id, job_type, payload, created_by FROM vc_jobs" in self.query:
                return None
            if "FROM vc_companies WHERE organization_id=%s AND id=%s" in self.query:
                return ("company-1",)
            if "FROM vc_evaluations" in self.query:
                return None
            raise AssertionError(self.query)

    class Connection:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def cursor(self): return Cursor()

    @contextmanager
    def tenant_connection(*_args):
        yield Connection()

    monkeypatch.setattr(jobs_module, "tenant_connection", tenant_connection)
    with pytest.raises(JobNotFoundError):
        PostgresJobRepository().enqueue_semantic_index(
            organization_id="org-1", user_id="member-1", idempotency_key="semantic-index-001",
            entity_type="evaluation", entity_id="evaluation-other", company_id="company-1",
        )


def test_semantic_index_retry_resets_only_embedding_stage_and_records_audit(monkeypatch):
    calls = []

    class Cursor:
        rowcount = 1
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def execute(self, query, params=()): calls.append((query, params)); self.query = query
        def fetchone(self):
            if "RETURNING id, job_type" in self.query:
                return ("job-1", "semantic_index")
            return None

    class Connection:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def cursor(self): return Cursor()

    @contextmanager
    def tenant_connection(*_args):
        yield Connection()

    monkeypatch.setattr(jobs_module, "tenant_connection", tenant_connection)

    assert PostgresJobRepository().retry("org-1", "member-1", "job-1") is True
    assert any("stage_key='embedding'" in query and "status='queued'" in query for query, _ in calls)
    audit = next((query, params) for query, params in calls if "vc_audit_events" in query)
    assert audit[1][3] == "retried semantic index job"


def test_semantic_index_cancellation_retains_review_state_after_reservation(monkeypatch):
    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def execute(self, query, _params=()): self.query = query
        def fetchone(self): return None

    class Connection:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def cursor(self): return Cursor()

    # The cancel statement checks for this attempt's reservation and leaves
    # the job awaiting review instead of making a provider retry automatic.
    captured = {}

    class CapturingCursor(Cursor):
        def execute(self, query, _params=()): captured["query"] = query

    class CapturingConnection(Connection):
        def cursor(self): return CapturingCursor()

    @contextmanager
    def capturing_tenant_connection(*_args):
        yield CapturingConnection()

    monkeypatch.setattr(jobs_module, "tenant_connection", capturing_tenant_connection)
    assert PostgresJobRepository().cancel("org-1", "member-1", "job-1") is False
    assert "vc_semantic_embedding_reservation_exists" in captured["query"]
    assert "job.id || ':' || job.attempt_count" in captured["query"]
    assert "THEN 'awaiting_review' ELSE 'cancelled' END" in captured["query"]


def test_bounded_worker_dispatches_semantic_index_job(monkeypatch):
    import api.worker as worker_module
    import api.notification_worker as notification_worker

    dispatched = []
    lease = JobLease("job-1", "org-1", "semantic_index", {
        "entity_type": "company", "entity_id": "company-1", "company_id": "company-1",
    }, "worker-1", 1, 1, "member-1")

    class Jobs:
        def enqueue_due_watchlist_refreshes(self, _org): pass
        def claim_next(self, *_args, **_kwargs): return lease

    monkeypatch.setenv("VC_BRAIN_SUPABASE_URL", "")
    monkeypatch.setenv("VC_BRAIN_SUPABASE_SERVICE_KEY", "")
    monkeypatch.setattr(notification_worker, "deliver_one_slack_notification", lambda *_args: False)
    monkeypatch.setattr(
        "api.semantic_index_worker.process_semantic_index",
        lambda given_lease, jobs: dispatched.append((given_lease, jobs)),
    )

    repository = Jobs()
    worker = worker_module.BoundedWorker(organization_ids=["org-1"], jobs=repository)
    assert worker.run_once() is True
    assert dispatched == [(lease, repository)]


def test_semantic_index_worker_loads_only_selected_tenant_summary_and_finishes(monkeypatch):
    import api.semantic_index_worker as index_worker

    calls = []

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def execute(self, query, params=()): calls.append((query, params)); self.query = query
        def fetchone(self): return ("Acme", "Climate", "Seed", "Berlin", {"description": "Grid storage"})

    class Connection:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def cursor(self): return Cursor()

    @contextmanager
    def tenant_connection(org, user):
        calls.append(("tenant", (org, user)))
        yield Connection()

    class Jobs:
        def __init__(self): self.calls = []
        def checkpoint(self, *args, **kwargs): self.calls.append(("checkpoint", args, kwargs))
        def finish(self, *args, **kwargs): self.calls.append(("finish", args, kwargs))
        def retry_later(self, *args, **kwargs): pytest.fail("indexing must not retry automatically")

    monkeypatch.setattr(index_worker, "tenant_connection", tenant_connection)
    monkeypatch.setattr(index_worker.semantic_search, "index_summary", lambda *args, **kwargs: calls.append(("index", {"args": args, **kwargs})) or {"status": "indexed"})
    lease = JobLease("job-1", "org-1", "semantic_index", {
        "entity_type": "company", "entity_id": "company-1", "company_id": "company-1",
    }, "worker-1", 1, 1, "member-1")
    jobs = Jobs()

    index_worker.process_semantic_index(lease, jobs)

    index_call = next(value[1] for value in calls if value[0] == "index")
    assert index_call["args"] == ("org-1", "member-1")
    assert index_call["entity_type"] == "company"
    assert "Acme" in index_call["summary"] and "Grid storage" in index_call["summary"]
    assert "deck_text" not in index_call["summary"]
    assert any("profile" in query for query, _ in calls if isinstance(query, str))
    assert jobs.calls[-1] == ("finish", (lease, "succeeded"), {})


@pytest.mark.parametrize(
    "service_result, expected_code",
    [
        ({"status": "disabled"}, "semantic_embeddings_disabled"),
        ({"status": "budget_exhausted"}, "budget_cap_exceeded"),
        ({"status": "uncertain"}, "provider_outcome_uncertain"),
        ({"status": "provider_unavailable"}, "embedding_provider_unavailable"),
        ({"status": "invalid_vector"}, "embedding_invalid_output"),
        ({"status": "indexed_persistence_failed"}, "embedding_persistence_failed"),
    ],
)
def test_semantic_index_worker_surfaces_failures_without_automatic_retry(monkeypatch, service_result, expected_code):
    import api.semantic_index_worker as index_worker

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def execute(self, *_args, **_kwargs): pass
        def fetchone(self): return ("Acme", "Climate", "Seed", "Berlin", {})

    class Connection:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def cursor(self): return Cursor()

    @contextmanager
    def tenant_connection(*_args):
        yield Connection()

    class Jobs:
        def __init__(self): self.finished = []
        def checkpoint(self, *_args, **_kwargs): pass
        def finish(self, *args, **kwargs): self.finished.append((args, kwargs))
        def retry_later(self, *_args, **_kwargs): pytest.fail("semantic provider work needs explicit retry")

    monkeypatch.setattr(index_worker, "tenant_connection", tenant_connection)
    monkeypatch.setattr(index_worker.semantic_search, "index_summary", lambda *_args, **_kwargs: service_result)
    lease = JobLease("job-1", "org-1", "semantic_index", {
        "entity_type": "company", "entity_id": "company-1", "company_id": "company-1",
    }, "worker-1", 1, 1, "member-1")
    jobs = Jobs()

    index_worker.process_semantic_index(lease, jobs)

    args, kwargs = jobs.finished[-1]
    assert args[:2] == (lease, "awaiting_review")
    assert kwargs["failure_code"] == expected_code

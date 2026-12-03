from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from api.jobs import JobLease
import api.sourcing_worker as sourcing_worker


class FakeJobs:
    def __init__(self, checkpoint=None, reservation=True, checkpoint_error=None):
        self.saved_checkpoint = checkpoint
        self.reservation = reservation
        self.checkpoint_error = checkpoint_error
        self.checkpoints = []
        self.completed = []
        self.finished = []
        self.heartbeat_count = 0

    def get_stage_checkpoint(self, lease, stage_key):
        return self.saved_checkpoint

    def heartbeat(self, lease, lease_seconds=60):
        self.heartbeat_count += 1

    def checkpoint(self, lease, stage_key, status, checkpoint, **kwargs):
        if self.checkpoint_error:
            raise self.checkpoint_error
        self.saved_checkpoint = checkpoint
        self.checkpoints.append((status, checkpoint))

    def reserve_evaluation_budget(self, lease, amount):
        self.reserved_amount = amount
        return self.reservation

    def complete_sourcing_preview(self, **kwargs):
        self.completed.append(kwargs)

    def finish(self, lease, status, **kwargs):
        self.finished.append((status, kwargs))


def _lease(payload=None):
    return JobLease("job-1", "org-1", "sourcing_preview", payload or {
        "query": "climate storage", "sources": ["github", "linkedin"], "max_results": 8,
    }, "worker-1", 1, 1, "user-1")


def test_worker_checkpoints_source_results_and_completes_review_preview(monkeypatch):
    jobs = FakeJobs()
    monkeypatch.setattr(sourcing_worker.tavily_client, "is_live", lambda: False)
    called = []
    monkeypatch.setattr(sourcing_worker, "run_scanners", lambda query, sources, **kwargs: (
        called.append(sources[0]) or SimpleNamespace(to_dict=lambda: {
            "signals": [{"signal_id": sources[0], "source": sources[0]}], "errors": {},
        })
    ))

    sourcing_worker.process_sourcing_preview(_lease(), jobs)

    assert called == ["github", "linkedin"]
    assert jobs.completed[0]["status"] == "succeeded"
    assert jobs.completed[0]["actor_user_id"] == "user-1"
    assert [item["signal_id"] for item in jobs.completed[0]["signals"]] == ["github", "linkedin"]
    assert jobs.saved_checkpoint["completed_sources"] == ["github", "linkedin"]


def test_expired_paid_call_checkpoint_requires_review_without_duplicate_provider_call(monkeypatch):
    progress = {
        "completed_sources": [], "signals": [], "errors": {},
        "in_progress_source": "linkedin", "had_paid_search": True,
    }
    jobs = FakeJobs(checkpoint=progress)
    monkeypatch.setattr(sourcing_worker, "run_scanners", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("must not repeat uncertain paid call")))

    sourcing_worker.process_sourcing_preview(_lease({
        "query": "climate storage", "sources": ["linkedin"], "max_results": 8,
    }), jobs)

    assert jobs.completed[0]["status"] == "awaiting_review"
    assert jobs.completed[0]["failure_code"] == "provider_outcome_uncertain"
    assert jobs.completed[0]["signals"] == []


def test_paid_sourcing_reserves_remaining_calls_before_scanning(monkeypatch):
    jobs = FakeJobs()
    monkeypatch.setattr(sourcing_worker.tavily_client, "is_live", lambda: True)
    monkeypatch.setattr(sourcing_worker, "_search_price", lambda: Decimal("0.03"))
    calls = []
    monkeypatch.setattr(sourcing_worker, "run_scanners", lambda query, sources, **kwargs: (
        calls.append(sources[0]) or SimpleNamespace(to_dict=lambda: {"signals": [], "errors": {}})
    ))

    sourcing_worker.process_sourcing_preview(_lease({
        "query": "climate storage", "sources": ["linkedin", "x"], "max_results": 8,
    }), jobs)

    assert jobs.reserved_amount == "0.06"
    assert calls == ["linkedin", "x"]
    assert jobs.completed[0]["usage"].search_queries == 0


def test_unavailable_source_remains_retryable_without_losing_successful_source_results(monkeypatch):
    jobs = FakeJobs()
    monkeypatch.setattr(sourcing_worker.tavily_client, "is_live", lambda: False)
    monkeypatch.setattr(sourcing_worker, "run_scanners", lambda query, sources, **kwargs: SimpleNamespace(
        to_dict=lambda: {
            "signals": [{"signal_id": sources[0], "source": sources[0]}] if sources[0] == "github" else [],
            "errors": {sources[0]: "Indexed search provider unavailable"} if sources[0] == "arxiv" else {},
        }
    ))

    sourcing_worker.process_sourcing_preview(_lease({
        "query": "climate storage", "sources": ["github", "arxiv"], "max_results": 8,
    }), jobs)

    checkpoint = jobs.saved_checkpoint
    assert checkpoint["completed_sources"] == ["github"]
    assert checkpoint["errors"] == {"arxiv": "Indexed search provider unavailable"}
    assert [item["signal_id"] for item in jobs.completed[0]["signals"]] == ["github"]
    assert jobs.completed[0]["status"] == "partial"


def test_unexpected_worker_exception_preserves_checkpoint_for_review(monkeypatch):
    jobs = FakeJobs(checkpoint={
        "completed_sources": ["github"], "signals": [{"signal_id": "github"}], "errors": {},
    })
    monkeypatch.setattr(sourcing_worker, "run_scanners", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("provider timeout")))

    sourcing_worker.process_sourcing_preview(_lease({
        "query": "climate storage", "sources": ["linkedin"], "max_results": 8,
    }), jobs)

    assert jobs.completed[0]["status"] == "awaiting_review"
    assert jobs.completed[0]["failure_code"] == "sourcing_worker_exception"
    assert jobs.completed[0]["signals"] == [{"signal_id": "github"}]


def test_cancelled_or_fenced_worker_does_not_start_a_source_call(monkeypatch):
    from api.jobs import StaleLeaseError

    jobs = FakeJobs(checkpoint_error=StaleLeaseError("job was cancelled"))
    monkeypatch.setattr(sourcing_worker.tavily_client, "is_live", lambda: False)
    monkeypatch.setattr(sourcing_worker, "run_scanners", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("stale worker must not scan")))

    sourcing_worker.process_sourcing_preview(_lease({
        "query": "climate storage", "sources": ["github"], "max_results": 8,
    }), jobs)

    assert jobs.completed == []
    assert jobs.saved_checkpoint is None

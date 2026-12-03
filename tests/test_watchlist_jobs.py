from __future__ import annotations

from datetime import datetime, timezone
import threading

import api.jobs as jobs_module
from api.jobs import JobLease, PostgresJobRepository
import api.worker as worker_module
from api.worker import BoundedWorker, _watchlist_change_summary


def test_due_watchlists_are_claimed_atomically_and_become_durable_jobs(monkeypatch):
    scheduled_at = datetime(2027, 1, 2, tzinfo=timezone.utc)

    class Cursor:
        def __init__(self):
            self.calls = []
            self.rows = [("watch-1", "company-1", "user-1", scheduled_at)]

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def execute(self, query, params=()):
            self.calls.append((query, params))

        def fetchall(self):
            rows, self.rows = self.rows, []
            return rows

    class Connection:
        def __init__(self):
            self.cursor_instance = Cursor()

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def cursor(self):
            return self.cursor_instance

    connection = Connection()
    monkeypatch.setattr(jobs_module, "tenant_connection", lambda *_args: connection)
    assert PostgresJobRepository().enqueue_due_watchlist_refreshes("org-1", limit=4) == 1
    schedule_sql, schedule_params = connection.cursor_instance.calls[0]
    assert "FOR UPDATE SKIP LOCKED" in schedule_sql
    assert schedule_params == ("org-1", 4, "org-1")
    insert_sql, insert_params = connection.cursor_instance.calls[1]
    assert "'watchlist_refresh'" in insert_sql
    assert insert_params[1] == "org-1"
    assert insert_params[2].startswith("watchlist:watch-1:")
    assert '"company_id": "company-1"' in insert_params[3]


def test_worker_schedules_watchlists_before_claim_and_dispatches_refresh(monkeypatch):
    lease = JobLease(
        job_id="job-1", organization_id="org-1", job_type="watchlist_refresh",
        payload={"watchlist_id": "watch-1", "company_id": "company-1"},
        worker_id="worker-1", fencing_token=1, attempt_count=1,
    )

    class Jobs:
        def __init__(self):
            self.enqueued = []
            self.claimed = []

        def enqueue_due_watchlist_refreshes(self, organization_id):
            self.enqueued.append(organization_id)
            return 0

        def claim_next(self, organization_id, worker_id, lease_seconds):
            self.claimed.append((organization_id, worker_id, lease_seconds))
            return lease

    jobs = Jobs()
    refreshed = []
    monkeypatch.setattr("api.worker.process_watchlist_refresh", lambda claimed, _jobs: refreshed.append(claimed.job_id))
    worker = BoundedWorker(["org-1"], jobs=jobs)
    assert worker.run_once() is True
    assert jobs.enqueued == ["org-1"]
    assert jobs.claimed[0][0] == "org-1"
    assert refreshed == ["job-1"]


def test_watchlist_change_summary_reports_new_sources_without_claiming_momentum():
    old = [{"title": "Old", "url": "https://news.example/old", "excerpt": "Old story"}]
    current = [
        *old,
        {"title": "New", "url": "https://news.example/new", "excerpt": "New story"},
    ]
    change = _watchlist_change_summary("available", old, "available", current)
    assert change["kind"] == "new_indexed_sources"
    assert change["new_sources"] == [{
        "title": "New", "url": "https://news.example/new", "excerpt": "New story",
    }]
    assert "not establish business momentum" in change["interpretation"]
    assert change["updated_sources"] == []


def test_watchlist_change_summary_detects_stable_url_title_and_excerpt_changes_for_review():
    old = [{"title": "Launch delayed", "url": "https://news.example/story", "excerpt": "The launch is planned for June."}]
    current = [{"title": "Launch moves to September", "url": "https://news.example/story", "excerpt": "The launch is planned for September."}]

    change = _watchlist_change_summary("available", old, "available", current)

    assert change["kind"] == "indexed_source_content_changed"
    assert change["new_sources"] == []
    assert change["removed_sources"] == []
    assert change["updated_sources"] == [{
        "url": "https://news.example/story",
        "previous_title": "Launch delayed",
        "title": "Launch moves to September",
        "previous_excerpt": "The launch is planned for June.",
        "excerpt": "The launch is planned for September.",
    }]
    assert "Review the linked original" in change["interpretation"]
    assert "not verified company momentum" in change["interpretation"]


def test_watchlist_change_summary_ignores_result_order_and_formatting_only_changes():
    old = [
        {"title": "Alpha", "url": "https://news.example/a", "excerpt": "A new product launch"},
        {"title": "Beta", "url": "https://news.example/b", "excerpt": "Second source"},
    ]
    current = [
        {"title": " BETA ", "url": "https://news.example/b", "excerpt": "Second source"},
        {"title": "alpha", "url": "https://news.example/a", "excerpt": "A   new product\nlaunch"},
    ]

    change = _watchlist_change_summary("available", old, "available", current)

    assert change["kind"] == "no_new_sources"
    assert change["updated_sources"] == []


def test_watchlist_change_summary_does_not_turn_outage_or_recovery_into_signal():
    outage = _watchlist_change_summary("available", [], "unavailable", [])
    recovered = _watchlist_change_summary("unavailable", [], "available", [
        {"title": "Result", "url": "https://news.example/result", "excerpt": ""},
    ])
    assert outage["kind"] == "source_unavailable"
    assert outage["new_sources"] == []
    assert outage["updated_sources"] == []
    assert recovered["kind"] == "source_recovered"
    assert recovered["new_sources"] == []
    assert recovered["updated_sources"] == []
    assert "not compared" in recovered["interpretation"]


def test_watchlist_change_summary_explains_additions_and_disappearances_as_search_churn():
    old = [
        {"title": "Kept", "url": "https://news.example/kept", "excerpt": "Still indexed"},
        {"title": "Dropped", "url": "https://news.example/dropped", "excerpt": "No longer returned"},
    ]
    current = [
        old[0],
        {"title": "Added", "url": "https://news.example/added", "excerpt": "Newly returned"},
    ]

    change = _watchlist_change_summary("available", old, "available", current)

    assert change["kind"] == "new_indexed_sources"
    assert change["previous_status"] == change["status"] == "available"
    assert change["previous_source_count"] == change["source_count"] == 2
    assert [item["url"] for item in change["new_sources"]] == ["https://news.example/added"]
    assert [item["url"] for item in change["removed_sources"]] == ["https://news.example/dropped"]
    assert "provider coverage or query configuration" in change["interpretation"]
    assert "not establish business momentum" in change["interpretation"]


def test_watchlist_change_summary_explains_disappearance_only_without_momentum_claim():
    change = _watchlist_change_summary(
        "available", [{"title": "Story", "url": "https://news.example/story"}], "empty", [],
    )
    assert change["kind"] == "indexed_sources_disappeared"
    assert change["removed_sources"][0]["url"] == "https://news.example/story"
    assert change["new_sources"] == []
    assert "do not establish business momentum" in change["interpretation"]


def test_watchlist_refresh_renews_lease_for_its_entire_lifecycle(monkeypatch):
    lease = JobLease(
        job_id="job-1", organization_id="org-1", job_type="watchlist_refresh",
        payload={"watchlist_id": "watch-1", "company_id": "company-1"},
        worker_id="worker-1", fencing_token=1, attempt_count=1,
    )
    heartbeat_started = threading.Event()
    heartbeat_stopped = threading.Event()

    def fake_heartbeat_loop(_lease, _jobs, stop, _lost):
        heartbeat_started.set()
        stop.wait(1)
        heartbeat_stopped.set()

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def execute(self, *_args):
            return None

        def fetchone(self):
            return None

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def cursor(self):
            return Cursor()

    class Jobs:
        def finish(self, *_args, **_kwargs):
            assert heartbeat_started.wait(1)

    monkeypatch.setattr(worker_module, "_heartbeat_loop", fake_heartbeat_loop)
    monkeypatch.setattr(worker_module, "tenant_connection", lambda *_args: Connection())

    worker_module.process_watchlist_refresh(lease, Jobs())

    assert heartbeat_started.is_set()
    assert heartbeat_stopped.is_set()

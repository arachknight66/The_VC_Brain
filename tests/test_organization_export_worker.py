from __future__ import annotations

import hashlib
from datetime import datetime, timezone

import pytest

import api.organization_export_worker as export_worker
from api.jobs import JobLease


def test_worker_reserves_uploads_and_fence_saves_export_before_succeeding(monkeypatch):
    export_id = "export-record-1"
    tables = {
        "vc_organizations": [{"id": "org-a", "name": "Fund A"}],
        "vc_artifacts": [{"id": "artifact-1", "organization_id": "org-a", "object_key": "org-hash/decks/deck.pdf", "content_type": "application/pdf", "sha256": hashlib.sha256(b"deck").hexdigest()}],
    }

    class Storage:
        def __init__(self):
            self.uploaded = []

        def download(self, key, *, max_bytes):
            assert key == "org-hash/decks/deck.pdf"
            assert max_bytes == export_worker.MAX_PRIVATE_ARTIFACT_BYTES
            return b"deck"

        def upload(self, key, data, content_type):
            self.uploaded.append((key, data, content_type))

        def delete_if_exists(self, _key):
            raise AssertionError("successful attempt must retain its bundle")

    class Jobs:
        def __init__(self):
            self.calls = []

        def heartbeat(self, lease): self.calls.append(("heartbeat", lease.job_id))
        def checkpoint(self, lease, stage, status, checkpoint): self.calls.append(("checkpoint", stage, status, checkpoint))
        def prepare_organization_export_attempt(self, lease, **kwargs): self.calls.append(("prepare", lease.job_id))
        def reserve_artifact_storage(self, **kwargs): self.calls.append(("reserve", kwargs)); return "reserved"
        def set_artifact_storage_object_key(self, **kwargs): self.calls.append(("object_key", kwargs))
        def complete_organization_export(self, lease, **kwargs): self.calls.append(("complete", kwargs))
        def cancel_artifact_storage_reservation(self, **kwargs): self.calls.append(("cancel", kwargs))
        def finish(self, lease, status, **kwargs): self.calls.append(("finish", status, kwargs))
        def retry_later(self, lease, **kwargs): self.calls.append(("retry", kwargs)); return True

    storage = Storage()
    jobs = Jobs()
    monkeypatch.setattr(export_worker, "_load_organization_snapshot", lambda *_args: ("2026-11-16T00:00:00+00:00", tables))
    monkeypatch.setattr(export_worker.SupabasePrivateStorage, "from_environment", lambda: storage)
    lease = JobLease("job-1", "org-a", "organization_export", {"export_id": export_id}, "worker-1", 3, 1, "admin-1")

    export_worker.process_organization_export(lease, jobs)

    assert storage.uploaded and storage.uploaded[0][2] == "application/zip"
    archive_key, archive_bytes, _ = storage.uploaded[0]
    assert archive_key.endswith("/exports/job-1/3.zip")
    reservation = next(call[1] for call in jobs.calls if call[0] == "reserve")
    assert reservation["byte_size"] == len(archive_bytes)
    assert reservation["idempotency_key"] == "organization-export:job-1:3"
    assert next(call[1] for call in jobs.calls if call[0] == "complete")["sha256"] == hashlib.sha256(archive_bytes).hexdigest()
    assert jobs.calls[-1][0:2] == ("finish", "succeeded")


def test_worker_retries_database_or_storage_outage_without_failing_the_job(monkeypatch):
    class Storage:
        def download(self, *_args, **_kwargs): raise RuntimeError("storage outage")

    class Jobs:
        def __init__(self): self.calls = []
        def heartbeat(self, _lease): pass
        def checkpoint(self, *_args): pass
        def prepare_organization_export_attempt(self, *_args, **_kwargs): pass
        def reserve_artifact_storage(self, **_kwargs): raise AssertionError("must not reserve incomplete archive")
        def finish(self, *_args, **_kwargs): raise AssertionError("temporary outage should be retried")
        def retry_later(self, _lease, **kwargs): self.calls.append(kwargs); return True
        def cancel_artifact_storage_reservation(self, **kwargs): self.calls.append(kwargs)

    monkeypatch.setattr(export_worker, "_load_organization_snapshot", lambda *_args: ("2026-11-16T00:00:00+00:00", {
        "vc_artifacts": [{"id": "artifact-1", "organization_id": "org-a", "object_key": "key", "content_type": "application/pdf", "sha256": "0" * 64}],
    }))
    monkeypatch.setattr(export_worker.SupabasePrivateStorage, "from_environment", lambda: Storage())
    jobs = Jobs()
    lease = JobLease("job-1", "org-a", "organization_export", {"export_id": "export-1"}, "worker-1", 1, 1, "admin-1")
    export_worker.process_organization_export(lease, jobs)
    assert jobs.calls == [{"failure_code": "organization_export_retryable", "failure_detail": "Organization export could not read one or more private artifacts", "delay_seconds": 30}]


def test_worker_restart_cleans_ambiguous_publication_before_fenced_retry(monkeypatch):
    """A new process attempt removes any bundle left by a lost publish response."""
    tables = {"vc_organizations": [{"id": "org-a", "name": "Fund A"}]}

    class Storage:
        def __init__(self):
            self.objects = {}
            self.deleted = []

        def upload(self, key, data, content_type):
            assert content_type == "application/zip"
            self.objects[key] = data

        def delete_if_exists(self, key):
            self.deleted.append(key)
            self.objects.pop(key, None)

    class Jobs:
        def __init__(self):
            self.published = None
            self.reservations = {}
            self.prepared = []
            self.retry_calls = []
            self.complete_calls = 0

        def heartbeat(self, _lease): pass
        def checkpoint(self, *_args): pass
        def reserve_artifact_storage(self, **kwargs):
            self.reservations[kwargs["idempotency_key"]] = "reserved"
        def set_artifact_storage_object_key(self, **kwargs):
            self.reservations[kwargs["idempotency_key"]] = kwargs["object_key"]
        def prepare_organization_export_attempt(self, lease, *, storage):
            self.prepared.append(lease.fencing_token)
            previous_key = f"organization-export:{lease.job_id}:{lease.fencing_token - 1}"
            old_object = self.reservations.get(previous_key)
            if isinstance(old_object, str) and old_object.endswith(".zip"):
                storage.delete_if_exists(old_object)
            self.reservations.pop(previous_key, None)
            if self.published:
                storage.delete_if_exists(self.published["object_key"])
                self.published = None
        def complete_organization_export(self, lease, **kwargs):
            self.complete_calls += 1
            self.published = {**kwargs, "fencing_token": lease.fencing_token}
            if self.complete_calls == 1:
                # The transaction committed but the worker lost its DB response.
                raise RuntimeError("connection dropped after commit")
        def finish(self, _lease, status, **_kwargs):
            assert status == "succeeded"
        def retry_later(self, _lease, **kwargs):
            self.retry_calls.append(kwargs)
            return True
        def cancel_artifact_storage_reservation(self, **_kwargs): pass

    storage = Storage()
    jobs = Jobs()
    monkeypatch.setattr(export_worker, "_load_organization_snapshot", lambda *_args: ("2026-11-16T00:00:00+00:00", tables))
    monkeypatch.setattr(export_worker.SupabasePrivateStorage, "from_environment", lambda: storage)

    first_lease = JobLease("job-restart", "org-a", "organization_export", {"export_id": "export-1"}, "worker-old", 3, 1, "admin-1")
    export_worker.process_organization_export(first_lease, jobs)

    assert jobs.retry_calls == [{
        "failure_code": "organization_export_retryable",
        "failure_detail": "Private export upload or publication failed; try again shortly.",
        "delay_seconds": 30,
    }]
    assert jobs.published is not None
    stale_key = jobs.published["object_key"]
    assert stale_key in storage.objects

    restarted_lease = JobLease("job-restart", "org-a", "organization_export", {"export_id": "export-1"}, "worker-new", 4, 2, "admin-1")
    export_worker.process_organization_export(restarted_lease, jobs)

    assert jobs.prepared == [3, 4]
    assert stale_key in storage.deleted
    assert stale_key not in storage.objects
    assert jobs.published["fencing_token"] == 4
    assert jobs.published["object_key"].endswith("/exports/job-restart/4.zip")
    assert jobs.retry_calls  # First attempt was scheduled for retry.


def test_snapshot_reads_allowlisted_tables_with_repeatable_read_tenant_context(monkeypatch):
    calls = []

    class Cursor:
        description = None
        current_rows = []

        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def execute(self, query, params=()):
            calls.append((query, params))
            if query.startswith("SELECT role FROM vc_memberships"):
                self.description = (("role",),)
                self.current_rows = [("admin",)]
            elif query == "SELECT transaction_timestamp()":
                self.description = (("generated_at",),)
                self.current_rows = [(datetime(2026, 11, 16, tzinfo=timezone.utc),)]
            elif '"vc_organizations"' in query:
                self.description = (("id",),)
                self.current_rows = [("org-a",)]
            else:
                self.description = (("organization_id",),)
                self.current_rows = []
        def fetchone(self): return self.current_rows[0]
        def fetchall(self): return self.current_rows
        def fetchmany(self, _size):
            rows, self.current_rows = self.current_rows, []
            return rows

    class Connection:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def cursor(self): return Cursor()

    contexts = []
    def tenant_connection(org, user, *, snapshot):
        contexts.append((org, user, snapshot))
        return Connection()

    monkeypatch.setattr(export_worker, "tenant_connection", tenant_connection)
    generated_at, tables = export_worker._load_organization_snapshot("org-a", "admin-a")
    assert contexts == [("org-a", "admin-a", True)]
    assert generated_at == "2026-11-16T00:00:00+00:00"
    assert tables["vc_organizations"] == [{"id": "org-a"}]
    assert not any("vc_slack_integrations" in query or "vc_platform_budget" in query for query, _ in calls)
    for query, params in calls[2:]:
        if '"vc_organizations"' in query:
            assert params[0] == "org-a"
        elif "vc_users" in query:
            assert params[0] == "org-a"
        else:
            assert "WHERE organization_id=%s" in query and params[0] == "org-a"


def test_snapshot_includes_aliases_and_evidence_linked_tracked_metrics(monkeypatch):
    sample_rows = {
        "vc_company_aliases": [("org-a", "alias-1")],
        "vc_tracked_metrics": [("org-a", "metric-1")],
        "vc_metric_observations": [("org-a", "observation-1")],
    }

    class Cursor:
        description = None
        current_rows = []

        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def execute(self, query, _params=()):
            if query.startswith("SELECT role FROM vc_memberships"):
                self.description = (("role",),)
                self.current_rows = [("admin",)]
            elif query == "SELECT transaction_timestamp()":
                self.description = (("generated_at",),)
                self.current_rows = [(datetime(2026, 11, 17, tzinfo=timezone.utc),)]
            elif '"vc_organizations"' in query:
                self.description = (("id",),)
                self.current_rows = [("org-a",)]
            elif "FROM vc_users AS users" in query:
                self.description = (("id",),)
                self.current_rows = []
            else:
                table = query.split('FROM "', 1)[1].split('"', 1)[0]
                self.description = (("organization_id",), ("id",))
                self.current_rows = sample_rows.get(table, [])
        def fetchone(self): return self.current_rows[0]
        def fetchmany(self, _size):
            rows, self.current_rows = self.current_rows, []
            return rows

    class Connection:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def cursor(self): return Cursor()

    monkeypatch.setattr(export_worker, "tenant_connection", lambda *_args, **_kwargs: Connection())
    _generated_at, tables = export_worker._load_organization_snapshot("org-a", "admin-a")

    assert tables["vc_company_aliases"] == [{"organization_id": "org-a", "id": "alias-1"}]
    assert tables["vc_tracked_metrics"] == [{"organization_id": "org-a", "id": "metric-1"}]
    assert tables["vc_metric_observations"] == [{"organization_id": "org-a", "id": "observation-1"}]

from __future__ import annotations

from api.jobs import JobLease
from api.worker import BoundedWorker


class AlwaysQueuedJobs:
    def __init__(self):
        self.serviced: list[str] = []

    def enqueue_due_watchlist_refreshes(self, _organization_id: str) -> int:
        return 0

    def claim_next(self, organization_id: str, worker_id: str, lease_seconds: int) -> JobLease:
        return JobLease(
            job_id=f"job-{organization_id}", organization_id=organization_id,
            job_type="unsupported_test_job", payload={}, worker_id=worker_id,
            fencing_token=1, attempt_count=1,
        )

    def finish(self, lease: JobLease, status: str, **_kwargs) -> None:
        self.serviced.append(lease.organization_id)


def test_worker_rotates_across_backlogged_organizations(monkeypatch):
    jobs = AlwaysQueuedJobs()
    worker = BoundedWorker(["org-a", "org-b"], jobs=jobs)
    monkeypatch.setattr("api.notification_worker.deliver_one_slack_notification", lambda *_args: False)

    worker.run_once()
    worker.run_once()

    assert jobs.serviced == ["org-a", "org-b"]


def test_worker_reconciles_stale_private_storage_reservations_per_tenant(monkeypatch):
    monkeypatch.setenv("VC_BRAIN_SUPABASE_URL", "https://project.supabase.co")
    monkeypatch.setenv("VC_BRAIN_SUPABASE_SERVICE_KEY", "server-key")
    monkeypatch.setattr("api.notification_worker.deliver_one_slack_notification", lambda *_args: False)

    stores = []
    class Storage:
        @classmethod
        def from_environment(cls):
            stores.append(cls())
            return stores[-1]

    monkeypatch.setattr("api.private_storage.SupabasePrivateStorage.from_environment", Storage.from_environment)

    class IdleJobs:
        def __init__(self): self.reconciled = []
        def reconcile_stale_artifact_storage_reservations(self, **kwargs):
            self.reconciled.append(kwargs["organization_id"])
            return 0
        def enqueue_due_watchlist_refreshes(self, _organization_id): return 0
        def claim_next(self, *_args, **_kwargs): return None

    jobs = IdleJobs()
    worker = BoundedWorker(["org-a", "org-b"], jobs=jobs)
    worker.run_once()
    worker.run_once()

    assert jobs.reconciled == ["org-a", "org-b"]
    assert len(stores) == 2

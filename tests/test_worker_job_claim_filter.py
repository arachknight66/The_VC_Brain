from api.jobs import PostgresJobRepository
import api.jobs as jobs_module


def test_worker_claim_query_excludes_job_types_it_cannot_execute(monkeypatch):
    class Cursor:
        rowcount = 0

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def execute(self, query, params=()):
            self.calls.append((query, params))

        def fetchone(self):
            return None

        calls = []

    class Connection:
        cursor_instance = Cursor()

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def cursor(self):
            return self.cursor_instance

    connection = Connection()
    Cursor.calls = []
    monkeypatch.setattr(jobs_module, "tenant_connection", lambda *_args: connection)

    lease = PostgresJobRepository().claim_next("org-1", "worker-1")

    assert lease is None
    claim_query, claim_params = Cursor.calls[-1]
    assert "job_type = ANY(%s)" in claim_query
    assert claim_params[1] == ["evaluation", "watchlist_refresh", "sourcing_preview", "semantic_index", "organization_export", "organization_deletion_purge"]


def test_expired_attempt_cleanup_is_limited_to_supported_worker_jobs(monkeypatch):
    class Cursor:
        rowcount = 0
        calls = []

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def execute(self, query, params=()):
            self.calls.append((query, params))

        def fetchone(self):
            return None

    class Connection:
        cursor_instance = Cursor()

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def cursor(self):
            return self.cursor_instance

    Cursor.calls = []
    monkeypatch.setattr(jobs_module, "tenant_connection", lambda *_args: Connection())

    PostgresJobRepository().claim_next("org-1", "worker-1")

    cleanup_query, cleanup_params = Cursor.calls[2]
    assert "job_type = ANY(%s)" in cleanup_query
    assert cleanup_params[1] == ["evaluation", "watchlist_refresh", "sourcing_preview", "semantic_index", "organization_export", "organization_deletion_purge"]
    uncertain_query, uncertain_params = Cursor.calls[0]
    assert "status='awaiting_review'" in uncertain_query
    assert "reservation.settled_usd IS NULL" in uncertain_query
    assert "evaluation_attempt_' || job.attempt_count" in uncertain_query
    assert uncertain_params == ("org-1",)

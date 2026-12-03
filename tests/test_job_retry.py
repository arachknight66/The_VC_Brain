from __future__ import annotations

from pathlib import Path

import api.jobs as jobs_module
from api.jobs import PostgresJobRepository


def test_manual_retry_only_targets_supported_durable_jobs(monkeypatch):
    class Cursor:
        rowcount = 0

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def execute(self, query, params=()):
            self.query = query
            self.params = params

        def fetchone(self):
            return None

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

    assert PostgresJobRepository().retry("org-1", "user-1", "job-1") is False
    assert "job_type IN ('evaluation', 'sourcing_preview', 'semantic_index', 'organization_export')" in connection.cursor_instance.query
    assert "job_type NOT IN ('sourcing_preview','semantic_index') OR created_by = %s" in connection.cursor_instance.query
    assert connection.cursor_instance.params == ("org-1", "job-1", "user-1")


def test_cancel_only_allows_sourcing_preview_creator_to_mutate(monkeypatch):
    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def execute(self, query, params=()):
            self.query = query
            self.params = params

        def fetchone(self):
            return None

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

    assert PostgresJobRepository().cancel("org-1", "user-1", "job-1") is False
    assert "job_type NOT IN ('sourcing_preview','semantic_index') OR job.created_by=%s" in connection.cursor_instance.query
    assert connection.cursor_instance.params == ("org-1", "job-1", "user-1")


def test_cancel_with_unsettled_evaluation_reservation_requires_review(monkeypatch):
    class Cursor:
        def __init__(self):
            self.calls = []
            self.rowcount = 1

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def execute(self, query, params=()):
            self.calls.append((query, params))

        def fetchone(self):
            return ("job-1", "evaluation", "awaiting_review", 2)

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

    assert PostgresJobRepository().cancel("org-1", "user-1", "job-1") is True

    cancel_sql, cancel_params = connection.cursor_instance.calls[0]
    assert "reservation.settled_usd IS NULL" in cancel_sql
    assert "THEN 'awaiting_review' ELSE 'cancelled' END" in cancel_sql
    assert "THEN 'provider_outcome_uncertain' ELSE NULL END" in cancel_sql
    assert "lease_owner = NULL, lease_expires_at = NULL" in cancel_sql
    assert cancel_params == ("org-1", "job-1", "user-1")
    assert connection.cursor_instance.calls[1] == (
        "SELECT vc_settle_cancelled_evaluation_uncertain(%s, %s, %s)",
        ("org-1", "job-1", 2),
    )
    assert "VALUES (%s, %s, %s)" in connection.cursor_instance.calls[2][0]
    assert connection.cursor_instance.calls[2][1] == ("org-1", "job-1", "awaiting_review")


def test_cancel_uncertainty_migration_serializes_settlement_and_keeps_reserved_charge():
    migration = Path("migrations/postgres/0025_cancelled_evaluation_uncertain_usage.sql").read_text()
    settle_function = migration.split("CREATE OR REPLACE FUNCTION vc_settle_evaluation_usage(", 1)[1]

    assert "AND status = 'running'" in settle_function
    assert "AND lease_owner = p_worker_id AND fencing_token = p_fencing_token" in settle_function
    assert "FOR UPDATE;" in settle_function
    assert settle_function.index("PERFORM 1 FROM vc_jobs") < settle_function.index("FOR UPDATE;")
    assert "settled_usd = estimated_usd" in migration
    assert "outcome_uncertain = true" in migration


def test_job_status_does_not_offer_source_job_mutations_to_another_member(monkeypatch):
    class Cursor:
        def __init__(self, rows):
            self.rows = rows
            self.query = ""
            self.params = ()

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def execute(self, query, params=()):
            self.query = query
            self.params = params

        def fetchone(self):
            return self.rows[0]

        def fetchall(self):
            return []

    class Connection:
        def __init__(self):
            self.cursors = [
                Cursor([("job-1", "awaiting_review", "sources", None, None, None, None, None, 1, 3, "sourcing_preview", "owner-1")]),
                Cursor([]),
            ]

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def cursor(self):
            return self.cursors.pop(0)

    monkeypatch.setattr(jobs_module, "tenant_connection", lambda *_args: Connection())

    status = PostgresJobRepository().get_status("org-1", "member-2", "job-1")

    assert status["job_type"] == "sourcing_preview"
    assert status["recovery_actions"] == []

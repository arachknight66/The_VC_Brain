from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import api.v1 as api


class FakeCursor:
    def __init__(self, rows):
        self.rows = iter(rows)
        self.queries: list[tuple[str, tuple | None]] = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, query, params=None):
        self.queries.append((query, params))

    def fetchone(self):
        return next(self.rows)


def install_database(monkeypatch, cursor):
    identity = SimpleNamespace(organization_id="org-1", user_id="user-1")
    monkeypatch.setattr(api, "_identity", lambda _request: identity)

    class Connection:
        def cursor(self):
            return cursor

    @contextmanager
    def tenant_connection(organization_id, user_id):
        assert (organization_id, user_id) == ("org-1", "user-1")
        yield Connection()

    monkeypatch.setattr(api, "tenant_connection", tenant_connection)


def request(role="member"):
    return SimpleNamespace(state=SimpleNamespace(role=role))


def test_viewer_cannot_create_a_tracked_metric_before_database_access(monkeypatch):
    def database_access_forbidden(*_args):
        raise AssertionError("viewer request reached database")

    monkeypatch.setattr(api, "tenant_connection", database_access_forbidden)
    payload = api.TrackedMetricCreate(
        name="Monthly revenue", unit="USD", threshold_direction="above", threshold_value=100,
    )
    with pytest.raises(HTTPException) as denied:
        api.create_company_tracked_metric("company-1", payload, request("viewer"))
    assert denied.value.status_code == 403


def test_observation_submission_requires_the_exact_company_evidence_and_numeric_value(monkeypatch):
    cursor = FakeCursor([
        None,
        ("company-1", "users", True),
        ("The company reports 90 active users.", "retrieved_observation"),
        ("observation-1", "pending", datetime(2026, 11, 17, tzinfo=timezone.utc)),
        None,
    ])
    install_database(monkeypatch, cursor)
    payload = api.MetricObservationCreate(
        value=90, observed_on=date(2026, 11, 17), evidence_id="evidence-1",
        supporting_excerpt="reports 90 active users",
    )
    result = api.submit_metric_observation(
        "metric-1", payload, request(), idempotency_key="metric-submit-001",
    )
    assert result["review_status"] == "pending"
    assert result["replayed"] is False
    assert any("INSERT INTO vc_metric_observations" in query for query, _ in cursor.queries)

    bad_excerpt = api.MetricObservationCreate(
        value=91, observed_on=date(2026, 11, 17), evidence_id="evidence-1",
        supporting_excerpt="The company reports 90 active users.",
    )
    mismatch_cursor = FakeCursor([
        None,
        ("company-1", "users", True),
        ("The company reports 90 active users.", "retrieved_observation"),
    ])
    install_database(monkeypatch, mismatch_cursor)
    with pytest.raises(HTTPException) as mismatch:
        api.submit_metric_observation(
            "metric-1", bad_excerpt, request(), idempotency_key="metric-submit-002",
        )
    assert mismatch.value.status_code == 422
    assert not any("INSERT INTO vc_metric_observations" in query for query, _ in mismatch_cursor.queries)


def test_review_crossing_records_before_after_values_and_queues_minimal_slack_event(monkeypatch):
    cursor = FakeCursor([
        ("company-1", "Monthly active users", "users", "above", Decimal("100"), True),
        (Decimal("110"), date(2026, 10, 1), "pending", "user-2", "evidence-2"),
        (Decimal("90"), date(2026, 9, 1)),
        (datetime(2026, 11, 17, tzinfo=timezone.utc),),
        ("Meridian Bio",),
    ])
    install_database(monkeypatch, cursor)
    monkeypatch.setenv("VC_BRAIN_WEB_BASE_URL", "https://app.example.test")
    payload = api.MetricObservationReview(status="accepted")
    result = api.review_metric_observation("metric-1", "observation-2", payload, request())
    assert result["threshold_crossed"] is True
    assert result["replayed"] is False
    update_query = next(query for query, _ in cursor.queries if "UPDATE vc_metric_observations" in query)
    update_params = next(params for query, params in cursor.queries if query == update_query)
    assert update_params[:3] == ("accepted", "user-1", None)
    assert update_params[3:5] == (True, Decimal("90"))
    outbox_query = next(query for query, _ in cursor.queries if "INSERT INTO vc_notification_outbox" in query)
    outbox_params = next(params for query, params in cursor.queries if query == outbox_query)
    notification = json.loads(outbox_params[3])
    assert "90 → 110 users" in notification["text"]
    assert "The company reports" not in notification["text"]
    assert "https://app.example.test" in notification["text"]

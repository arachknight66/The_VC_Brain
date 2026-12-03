from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import api.v1 as api


@pytest.mark.parametrize("role", ["member", "viewer"])
@pytest.mark.parametrize("route_name", ["status", "events"])
def test_non_admin_cannot_inspect_organization_export_job_or_events(monkeypatch, role, route_name):
    identity = SimpleNamespace(organization_id="org-1", user_id=f"{role}-1")
    request = SimpleNamespace(state=SimpleNamespace(role=role))
    event_reads: list[str] = []
    monkeypatch.setattr(api, "_identity", lambda _request: identity)
    monkeypatch.setattr(api.jobs, "get_status", lambda *_args: {
        "job_id": "private-export-job", "job_type": "organization_export", "status": "failed",
        "failure": {"code": "archive_failed", "detail": "Private archive failure details"},
        "recovery_actions": ["retry"],
    })
    monkeypatch.setattr(api.jobs, "get_events", lambda *_args: event_reads.append("read") or [{
        "cursor": 1, "type": "export_object_published", "payload": {"private_path": "tenant/export.zip"},
    }])

    with pytest.raises(HTTPException) as denied:
        if route_name == "status":
            api.get_job_status("private-export-job", request)
        else:
            api.get_job_events("private-export-job", request)

    # Export details and lifecycle events are available from the dedicated
    # admin-only export endpoint, so generic job endpoints must not bypass it.
    assert denied.value.status_code in {403, 404}
    assert event_reads == []


@pytest.mark.parametrize("role", ["admin", "member", "viewer"])
def test_recent_job_list_hides_organization_export_jobs_from_non_admins(monkeypatch, role):
    identity = SimpleNamespace(organization_id="org-1", user_id=f"{role}-1")
    request = SimpleNamespace(state=SimpleNamespace(role=role))
    monkeypatch.setattr(api, "_identity", lambda _request: identity)
    monkeypatch.setattr(api.jobs, "list_recent", lambda *_args: [
        {"job_id": "evaluation-job", "job_type": "evaluation"},
        {"job_id": "private-export-job", "job_type": "organization_export"},
    ])

    result = api.list_recent_jobs(request)

    expected = ["evaluation-job", "private-export-job"] if role == "admin" else ["evaluation-job"]
    assert [job["job_id"] for job in result["jobs"]] == expected


def test_admin_can_read_organization_export_status_and_events_from_generic_job_routes(monkeypatch):
    identity = SimpleNamespace(organization_id="org-1", user_id="admin-1")
    request = SimpleNamespace(state=SimpleNamespace(role="admin"))
    monkeypatch.setattr(api, "_identity", lambda _request: identity)
    status = {"job_id": "private-export-job", "job_type": "organization_export", "status": "failed"}
    events = [{"cursor": 1, "type": "export_failed", "payload": {"code": "storage_unavailable"}}]
    monkeypatch.setattr(api.jobs, "get_status", lambda *_args: status)
    monkeypatch.setattr(api.jobs, "get_events", lambda *_args: events)

    assert api.get_job_status("private-export-job", request) is status
    assert api.get_job_events("private-export-job", request) == {"events": events, "next_cursor": 1}

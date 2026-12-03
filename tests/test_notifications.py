from __future__ import annotations

import json

import pytest
from cryptography.fernet import Fernet

from api.jobs import JobLease
from api.notifications import (
    NotificationConfigurationError,
    decrypt_webhook,
    encrypt_webhook,
    validate_slack_webhook,
)
from api.v1 import SlackWebhookUpdate
from api.worker import _enqueue_watchlist_slack_alert


def test_slack_webhook_requires_canonical_https_slack_endpoint():
    valid = "https://hooks.slack.com/services/T123/B456/secret-token"
    assert validate_slack_webhook(f" {valid} ") == valid
    for invalid in (
        "http://hooks.slack.com/services/T123/B456/token",
        "https://hooks.slack.com.attacker.example/services/T123/B456/token",
        "https://example.com/services/T123/B456/token",
        "https://user:pass@hooks.slack.com/services/T123/B456/token",
        "https://hooks.slack.com/services/T123/B456/token?redirect=evil",
    ):
        with pytest.raises(NotificationConfigurationError):
            validate_slack_webhook(invalid)


def test_slack_webhook_is_encrypted_and_key_must_be_configured(monkeypatch):
    webhook = "https://hooks.slack.com/services/T123/B456/secret-token"
    monkeypatch.delenv("VC_BRAIN_WEBHOOK_ENCRYPTION_KEY", raising=False)
    with pytest.raises(NotificationConfigurationError):
        encrypt_webhook(webhook)

    monkeypatch.setenv("VC_BRAIN_WEBHOOK_ENCRYPTION_KEY", Fernet.generate_key().decode())
    ciphertext = encrypt_webhook(webhook)
    assert webhook not in ciphertext
    assert decrypt_webhook(ciphertext) == webhook


def test_watchlist_outbox_contains_minimal_metadata_and_deep_link(monkeypatch):
    class Cursor:
        def __init__(self):
            self.calls = []

        def execute(self, query, params=()):
            self.calls.append((query, params))

        def fetchone(self):
            return ("Acme & Co",)

    cursor = Cursor()
    lease = JobLease(
        job_id="job-1", organization_id="org-1", job_type="watchlist_refresh",
        payload={"watchlist_id": "watch-1"}, worker_id="worker-1",
        fencing_token=1, attempt_count=1,
    )
    monkeypatch.setenv("VC_BRAIN_WEB_BASE_URL", "https://vcbrain.example")
    _enqueue_watchlist_slack_alert(
        cursor, lease, "company-1", {
            "kind": "new_indexed_sources",
            "new_sources": [{"title": "News", "url": "https://news.example/story", "excerpt": "private payload"}],
        },
    )
    assert len(cursor.calls) == 2
    insert_sql, params = cursor.calls[1]
    assert "ON CONFLICT (organization_id, event_key)" in insert_sql
    assert params[1] == "org-1"
    assert params[2] == "watchlist.new_indexed_sources"
    assert params[3] == "job-1:new-indexed-sources"
    payload = json.loads(params[4])
    assert "Acme &amp; Co" in payload["text"]
    assert "https://vcbrain.example/?organizationId=org-1&company=company-1" in payload["text"]
    assert "does not establish business momentum" in payload["text"]
    assert "private payload" not in payload["text"]


def test_watchlist_outbox_alerts_changed_indexed_content_without_sharing_snippets(monkeypatch):
    class Cursor:
        def __init__(self):
            self.calls = []

        def execute(self, query, params=()):
            self.calls.append((query, params))

        def fetchone(self):
            return ("Acme",)

    cursor = Cursor()
    lease = JobLease("job-1", "org-1", "watchlist_refresh", {}, "worker-1", 1, 1)
    _enqueue_watchlist_slack_alert(cursor, lease, "company-1", {
        "kind": "indexed_source_content_changed",
        "new_sources": [],
        "updated_sources": [{"url": "https://news.example/story", "excerpt": "private customer metric changed"}],
    })
    assert len(cursor.calls) == 2
    insert_sql, params = cursor.calls[1]
    assert "ON CONFLICT (organization_id, event_key)" in insert_sql
    assert params[2] == "watchlist.indexed_source_content_changed"
    assert params[3] == "job-1:indexed-source-content-changed"
    payload = json.loads(params[4])
    assert "title or search excerpt changed" in payload["text"]
    assert "review the original source" in payload["text"]
    assert "private customer metric changed" not in payload["text"]


def test_watchlist_outbox_skips_disappearances_and_empty_snapshots(monkeypatch):
    class Cursor:
        def __init__(self):
            self.calls = []

        def execute(self, query, params=()):
            self.calls.append((query, params))

    cursor = Cursor()
    lease = JobLease("job-1", "org-1", "watchlist_refresh", {}, "worker-1", 1, 1)
    _enqueue_watchlist_slack_alert(cursor, lease, "company-1", {
        "kind": "indexed_sources_disappeared", "new_sources": [], "updated_sources": [],
        "removed_sources": [{"url": "https://news.example/story"}],
    })
    assert cursor.calls == []


def test_admin_slack_configuration_persists_ciphertext_and_never_returns_secret(monkeypatch):
    import api.v1 as versioned_api
    from types import SimpleNamespace

    class Cursor:
        def __init__(self):
            self.calls = []

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def execute(self, query, params=()):
            self.calls.append((query, params))

    class Connection:
        def __init__(self):
            self.fake_cursor = Cursor()

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def cursor(self):
            return self.fake_cursor

    connection = Connection()
    monkeypatch.setattr(versioned_api, "tenant_connection", lambda *_args: connection)
    monkeypatch.setenv("VC_BRAIN_WEBHOOK_ENCRYPTION_KEY", Fernet.generate_key().decode())
    secret = "https://hooks.slack.com/services/T123/B456/secret-token"
    request = SimpleNamespace(state=SimpleNamespace(
        identity=SimpleNamespace(organization_id="org-1", user_id="user-1"), role="admin",
    ))
    response = versioned_api.set_slack_integration(SlackWebhookUpdate(webhook_url=secret), request)
    persisted = connection.fake_cursor.calls[0][1][1]
    assert response == {"configured": True}
    assert secret not in persisted
    assert decrypt_webhook(persisted) == secret


def test_non_admin_cannot_configure_slack(monkeypatch):
    import api.v1 as versioned_api
    from fastapi import HTTPException
    from types import SimpleNamespace

    monkeypatch.setattr(versioned_api, "tenant_connection", lambda *_args: pytest.fail("DB must not be opened"))
    request = SimpleNamespace(state=SimpleNamespace(
        identity=SimpleNamespace(organization_id="org-1", user_id="user-1"), role="member",
    ))
    with pytest.raises(HTTPException) as error:
        versioned_api.set_slack_integration(
            SlackWebhookUpdate(webhook_url="https://hooks.slack.com/services/T123/B456/token"),
            request,
        )
    assert error.value.status_code == 403


@pytest.mark.parametrize("role", ["member", "viewer"])
def test_members_and_viewers_can_read_organization_notification_delivery_status(monkeypatch, role):
    from types import SimpleNamespace
    import api.v1 as versioned_api

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def execute(self, query, params):
            assert "FROM vc_notification_outbox" in query
            assert params == ("org-1",)
        def fetchall(self): return []

    class Connection:
        def cursor(self): return Cursor()

    class Context:
        def __enter__(self): return Connection()
        def __exit__(self, *_args): return False

    monkeypatch.setattr(versioned_api, "tenant_connection", lambda *_args: Context())
    request = SimpleNamespace(state=SimpleNamespace(
        identity=SimpleNamespace(organization_id="org-1", user_id="user-1"), role=role,
    ))
    assert versioned_api.list_notifications(request) == {"notifications": []}


def test_admin_can_view_organization_notification_delivery_status(monkeypatch):
    from types import SimpleNamespace
    from datetime import datetime, timezone
    import api.v1 as versioned_api

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def execute(self, query, params):
            assert "FROM vc_notification_outbox" in query
            assert params == ("org-1",)
        def fetchall(self):
            return [("notification-1", "watchlist_new_sources", "failed", 3, "provider_unavailable", datetime(2026, 1, 1, tzinfo=timezone.utc), None)]

    class Connection:
        def cursor(self): return Cursor()

    class Context:
        def __enter__(self): return Connection()
        def __exit__(self, *_args): return False

    monkeypatch.setattr(versioned_api, "tenant_connection", lambda *_args: Context())
    request = SimpleNamespace(state=SimpleNamespace(
        identity=SimpleNamespace(organization_id="org-1", user_id="admin-1"), role="admin",
    ))
    response = versioned_api.list_notifications(request)
    assert response["notifications"][0]["failure_code"] == "provider_unavailable"


def test_slack_delivery_is_suppressed_after_organization_deletion(monkeypatch):
    import api.notification_worker as worker

    class Cursor:
        def __init__(self): self.calls = []
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def execute(self, query, params=()): self.calls.append((query, params))
        def fetchone(self):
            query = self.calls[-1][0]
            return ("2026-11-16T00:00:00Z",) if "FROM vc_organizations" in query else ("notification-1",)

    class Connection:
        def __init__(self): self.fake_cursor = Cursor()
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def cursor(self): return self.fake_cursor

    connection = Connection()
    monkeypatch.setattr(worker, "tenant_connection", lambda *_args: connection)
    monkeypatch.setattr(worker.requests, "post", lambda *_args, **_kwargs: pytest.fail("Slack must not be called"))

    eligible, failure_code, retry_delay = worker._post_if_organization_active(
        "org-1", "notification-1", "worker-1", "https://hooks.slack.com/services/T/B/token", {}, attempt=1,
    )

    assert not eligible
    assert failure_code is None
    assert retry_delay is None
    assert "FOR SHARE" in connection.fake_cursor.calls[0][0]
    assert "organization_deletion_requested" in connection.fake_cursor.calls[1][0]

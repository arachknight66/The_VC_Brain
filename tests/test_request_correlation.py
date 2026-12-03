from __future__ import annotations

import re
import json
import logging

from fastapi.testclient import TestClient

from api.main import app


def test_request_id_is_returned_and_safe_client_id_is_reused():
    response = TestClient(app).get("/health", headers={"X-Request-ID": "support.case-123"})

    assert response.headers["x-request-id"] == "support.case-123"


def test_missing_or_malformed_request_id_is_replaced_with_server_id():
    client = TestClient(app)

    missing = client.get("/health")
    malformed = client.get("/health", headers={"X-Request-ID": "bad\nforged"})

    assert re.fullmatch(r"[0-9a-f-]{36}", missing.headers["x-request-id"])
    assert re.fullmatch(r"[0-9a-f-]{36}", malformed.headers["x-request-id"])
    assert malformed.headers["x-request-id"] != "bad\nforged"


def test_early_auth_failure_is_correlated_and_logs_omit_query_secrets(monkeypatch, caplog):
    monkeypatch.setenv("VC_BRAIN_INTERNAL_JWT_SECRET", "x" * 40)
    caplog.set_level(logging.INFO, logger="vc_brain.http")
    response = TestClient(app).get("/api/v1/companies?api_key=do-not-log")

    assert response.status_code == 401
    request_id = response.headers["x-request-id"]
    message = next(record.message for record in caplog.records if record.name == "vc_brain.http")
    log = json.loads(message)
    assert log["request_id"] == request_id
    assert log["path"] == "/api/v1/companies"
    assert "do-not-log" not in message

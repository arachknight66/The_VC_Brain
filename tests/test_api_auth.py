from __future__ import annotations

from fastapi.testclient import TestClient

from api.main import app


def test_health_is_public_and_legacy_routes_are_removed():
    client = TestClient(app)

    assert client.get("/health").status_code == 200
    assert client.get("/founders").status_code == 404
    assert client.get("/scanners").status_code == 404
    assert client.get("/signals").status_code == 404
    assert client.get("/dashboard/summary").status_code == 404


def test_v1_routes_require_signed_identity_assertion(monkeypatch):
    monkeypatch.setenv("VC_BRAIN_INTERNAL_JWT_SECRET", "a" * 32)
    client = TestClient(app)

    response = client.get("/api/v1/organizations")
    assert response.status_code == 401
    assert "Identity assertion required" in response.json()["detail"]

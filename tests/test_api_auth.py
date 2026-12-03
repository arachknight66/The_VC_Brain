from __future__ import annotations

from fastapi.testclient import TestClient

from api.main import app


def test_service_token_protects_analysis_routes(monkeypatch):
    monkeypatch.setenv("NODE_ENV", "development")
    monkeypatch.setenv("VC_BRAIN_SERVICE_TOKEN", "test-service-secret")
    monkeypatch.setenv("VC_BRAIN_LEGACY_API_ENABLED", "true")
    client = TestClient(app)

    assert client.get("/health").status_code == 200
    assert client.get("/founders").status_code == 401
    assert client.get("/founders", headers={"x-vc-brain-service-token": "wrong"}).status_code == 401
    assert client.get("/founders", headers={"x-vc-brain-service-token": "test-service-secret"}).status_code == 200


def test_legacy_api_is_disabled_by_default_even_when_node_env_is_unset(monkeypatch):
    monkeypatch.delenv("VC_BRAIN_SERVICE_TOKEN", raising=False)
    monkeypatch.delenv("NODE_ENV", raising=False)
    monkeypatch.delenv("VC_BRAIN_LEGACY_API_ENABLED", raising=False)
    client = TestClient(app)
    assert client.get("/founders").status_code == 410


def test_legacy_api_requires_configured_service_token_when_explicitly_enabled(monkeypatch):
    monkeypatch.setenv("NODE_ENV", "development")
    monkeypatch.setenv("VC_BRAIN_LEGACY_API_ENABLED", "true")
    monkeypatch.delenv("VC_BRAIN_SERVICE_TOKEN", raising=False)
    client = TestClient(app)

    response = client.get("/founders")

    assert response.status_code == 503
    assert "service authentication is not configured" in response.json()["detail"]


def test_production_blocks_legacy_routes_even_when_enabled_and_token_is_valid(monkeypatch):
    monkeypatch.setenv("NODE_ENV", "production")
    monkeypatch.setenv("VC_BRAIN_LEGACY_API_ENABLED", "true")
    monkeypatch.setenv("VC_BRAIN_SERVICE_TOKEN", "test-service-secret")
    client = TestClient(app)

    response = client.get("/founders")

    assert response.status_code == 410
    assert "tenant-scoped versioned API" in response.json()["detail"]

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Response
from pydantic import ValidationError
from starlette.requests import Request

from api import v1


def _request(role: str = "member"):
    identity = SimpleNamespace(organization_id="org-a", user_id="user-a")
    return SimpleNamespace(state=SimpleNamespace(role=role, identity=identity), headers={})


def test_semantic_index_requires_external_provider_acknowledgment_and_target():
    with pytest.raises(ValidationError):
        v1.SemanticIndexRequest(entity_type="company", external_processing_acknowledged=False)
    with pytest.raises(ValidationError):
        v1.SemanticIndexRequest(entity_type="evaluation", external_processing_acknowledged=True)
    with pytest.raises(ValidationError):
        v1.SemanticIndexRequest(
            entity_type="company", evaluation_id="evaluation-a", external_processing_acknowledged=True,
        )


def test_semantic_search_defaults_to_lexical_and_returns_actual_mode(monkeypatch):
    identity = SimpleNamespace(organization_id="org-a", user_id="user-a")
    monkeypatch.setattr(v1, "_identity", lambda _request: identity)
    calls = []

    def search(org_id, user_id, query, *, limit, use_embeddings):
        calls.append((org_id, user_id, query, limit, use_embeddings))
        return {"results": [], "mode": "lexical", "embedding_status": "disabled"}

    monkeypatch.setattr(v1.semantic_search, "search", search)
    request = Request({"type": "http", "method": "GET", "path": "/api/v1/companies/semantic-search", "headers": []})

    result = v1.semantic_search_companies(request, "  climate adaptation  ", 7, False, False)

    assert result == {"results": [], "mode": "lexical", "embedding_status": "disabled"}
    assert calls == [("org-a", "user-a", "climate adaptation", 7, False)]


def test_semantic_search_requires_acknowledgment_before_external_embeddings(monkeypatch):
    identity = SimpleNamespace(organization_id="org-a", user_id="user-a")
    monkeypatch.setattr(v1, "_identity", lambda _request: identity)
    monkeypatch.setattr(v1.semantic_search, "search", lambda *_args, **_kwargs: pytest.fail("must not call provider"))
    request = Request({"type": "http", "method": "GET", "path": "/api/v1/companies/semantic-search", "headers": []})

    with pytest.raises(HTTPException) as error:
        v1.semantic_search_companies(request, "climate", 10, True, False)

    assert error.value.status_code == 422


def test_semantic_search_only_requests_vectors_after_explicit_acknowledgment(monkeypatch):
    identity = SimpleNamespace(organization_id="org-a", user_id="user-a")
    monkeypatch.setattr(v1, "_identity", lambda _request: identity)
    captured = {}

    def search(org_id, user_id, query, *, limit, use_embeddings):
        captured.update(org=org_id, user=user_id, query=query, limit=limit, use_embeddings=use_embeddings)
        return {"results": [], "mode": "vector", "embedding_status": "available"}

    monkeypatch.setattr(v1.semantic_search, "search", search)
    request = Request({"type": "http", "method": "GET", "path": "/api/v1/companies/semantic-search", "headers": []})

    response = v1.semantic_search_companies(request, "climate", 10, True, True)

    assert response["mode"] == "vector"
    assert captured == {
        "org": "org-a", "user": "user-a", "query": "climate", "limit": 10,
        "use_embeddings": True,
    }


def test_semantic_index_is_member_authenticated_idempotent_and_durable(monkeypatch):
    monkeypatch.setattr(v1, "_require_writer", lambda _request: None)
    monkeypatch.setattr(v1, "_identity", lambda _request: SimpleNamespace(organization_id="org-a", user_id="user-a"))
    captured = {}

    def enqueue(**kwargs):
        captured.update(kwargs)
        return {"job_id": "job-a", "replayed": True}

    monkeypatch.setattr(v1.jobs, "enqueue_semantic_index", enqueue)
    payload = v1.SemanticIndexRequest(
        entity_type="evaluation", evaluation_id="evaluation-a", external_processing_acknowledged=True,
    )
    response = Response()

    result = v1.enqueue_semantic_index("company-a", payload, _request(), response, "semantic-key-001")

    assert result == {"job_id": "job-a", "replayed": True, "status": "queued"}
    assert response.headers["Idempotency-Replayed"] == "true"
    assert captured == {
        "organization_id": "org-a", "user_id": "user-a", "company_id": "company-a",
        "entity_type": "evaluation", "entity_id": "evaluation-a", "idempotency_key": "semantic-key-001",
    }


def test_semantic_index_rejects_viewer_before_database_access(monkeypatch):
    monkeypatch.setattr(v1, "_identity", lambda _request: pytest.fail("viewer must be rejected first"))
    monkeypatch.setattr(v1.jobs, "enqueue_semantic_index", lambda **_kwargs: pytest.fail("viewer must not enqueue"))
    payload = v1.SemanticIndexRequest(entity_type="company", external_processing_acknowledged=True)

    with pytest.raises(HTTPException) as error:
        v1.enqueue_semantic_index("company-a", payload, _request("viewer"), Response(), "semantic-key-001")

    assert error.value.status_code == 403

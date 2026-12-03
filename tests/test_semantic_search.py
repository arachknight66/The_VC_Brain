from __future__ import annotations

import json
from contextlib import contextmanager
from decimal import Decimal
from types import SimpleNamespace

import pytest

from api import semantic_search


def _enable_embeddings(monkeypatch):
    monkeypatch.setenv("VC_BRAIN_ENABLE_SEMANTIC_SEARCH", "true")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("VC_BRAIN_OPENAI_EMBEDDING_USD_PER_1M", "0.02")


def _db_calls(monkeypatch, *, reserve=True):
    calls = []

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def execute(self, query, params=()): calls.append((query, params))
        def fetchone(self): return (reserve,)

    class Connection:
        def cursor(self): return Cursor()

    @contextmanager
    def tenant_connection(org_id, user_id):
        calls.append(("context", (org_id, user_id)))
        yield Connection()

    monkeypatch.setattr(semantic_search, "tenant_connection", tenant_connection)
    return calls


def test_embeddings_are_disabled_without_explicit_complete_configuration(monkeypatch):
    monkeypatch.delenv("VC_BRAIN_ENABLE_SEMANTIC_SEARCH", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("VC_BRAIN_OPENAI_EMBEDDING_USD_PER_1M", "0.02")
    monkeypatch.setattr(semantic_search, "urlopen", lambda *_a, **_k: pytest.fail("provider must stay disabled"))
    assert not semantic_search.embeddings_enabled()
    vector, status = semantic_search.embed("query", organization_id="org", user_id="user")
    assert vector is None
    assert status == "disabled"


def test_embedding_budget_denial_precedes_provider_call(monkeypatch):
    _enable_embeddings(monkeypatch)
    calls = _db_calls(monkeypatch, reserve=False)
    monkeypatch.setattr(semantic_search, "urlopen", lambda *_a, **_k: pytest.fail("budget denied"))

    vector, status = semantic_search.embed("climate adaptation", organization_id="org-a", user_id="user-a")

    assert vector is None
    assert status == "budget_exhausted"
    assert calls[1][0].strip().startswith("SELECT vc_reserve_semantic_embedding_usage")
    assert len(calls) == 2


def test_successful_embedding_is_reserved_before_call_and_settled_by_actual_tokens(monkeypatch):
    _enable_embeddings(monkeypatch)
    calls = _db_calls(monkeypatch, reserve=True)
    events = []
    vector_value = [0.0] * semantic_search.DIMENSIONS

    class Response:
        headers = {"Content-Length": "100"}
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def read(self, limit):
            assert limit == semantic_search.MAX_RESPONSE_BYTES + 1
            events.append("provider")
            return json.dumps({"data": [{"embedding": vector_value}], "usage": {"prompt_tokens": 12}}).encode()

    monkeypatch.setattr(semantic_search, "urlopen", lambda request, timeout: Response())
    # The mock DB call records reservation on cursor.execute; expose the trace
    # at the call boundary rather than relying on SQL result timing.
    def connection_factory(org_id, user_id):
        @contextmanager
        def context():
            calls.append(("context", (org_id, user_id)))

            class Cursor:
                def __enter__(self): return self
                def __exit__(self, *_args): return False
                def execute(self, query, params=()):
                    calls.append((query, params))
                    if "vc_reserve_semantic_embedding_usage" in query:
                        events.append("reserved")
                def fetchone(self): return (True,)

            class Connection:
                def cursor(self): return Cursor()
            yield Connection()
        return context()

    monkeypatch.setattr(semantic_search, "tenant_connection", lambda org, user: connection_factory(org, user))

    vector, status = semantic_search.embed("x" * 7, organization_id="org-a", user_id="user-a")

    assert vector == vector_value
    assert status == "available"
    assert events == ["reserved", "provider"]
    reserve = next(params for query, params in calls if "vc_reserve_semantic_embedding_usage" in query)
    settle = next(params for query, params in calls if "vc_settle_semantic_embedding_usage" in query)
    assert reserve[0] == "org-a"
    assert Decimal(reserve[2]) == Decimal("0.000000280")  # 14-token ceiling at $0.02 / million.
    assert Decimal(reserve[2]) > 0
    assert settle[0] == "org-a" and settle[1] == reserve[1]
    assert Decimal(settle[2]) == Decimal("0.000000240")
    assert settle[3] == 12 and settle[4] is False


def test_embedding_provider_failure_retains_estimate_as_uncertain(monkeypatch):
    _enable_embeddings(monkeypatch)
    calls = _db_calls(monkeypatch, reserve=True)
    monkeypatch.setattr(semantic_search, "urlopen", lambda *_a, **_k: (_ for _ in ()).throw(TimeoutError()))

    vector, status = semantic_search.embed("climate", organization_id="org-a", user_id="user-a")

    assert vector is None
    assert status == "uncertain"
    settle = next(params for query, params in calls if "vc_settle_semantic_embedding_usage" in query)
    reserve = next(params for query, params in calls if "vc_reserve_semantic_embedding_usage" in query)
    assert settle[2] == reserve[2]  # The full reservation is retained on uncertainty.
    assert settle[3] == 0
    assert settle[4] is True


def test_indexing_validates_tenant_ownership_before_provider_call(monkeypatch):
    _enable_embeddings(monkeypatch)

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def execute(self, *_args): pass
        def fetchone(self): return None

    class Connection:
        def cursor(self): return Cursor()

    @contextmanager
    def tenant_connection(_org, _user):
        yield Connection()

    monkeypatch.setattr(semantic_search, "tenant_connection", tenant_connection)
    monkeypatch.setattr(semantic_search, "urlopen", lambda *_a, **_k: pytest.fail("must validate before embedding"))

    result = semantic_search.index_summary(
        "org-a", "user-a", entity_type="company", entity_id="company-1",
        company_id="company-1", summary="Private summary",
    )
    assert result == {"status": "invalid_source"}


def test_indexing_same_model_and_summary_is_idempotent_without_provider_spend(monkeypatch):
    from contextlib import contextmanager

    class Cursor:
        last_query = ""
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def execute(self, query, _params=()): self.last_query = query
        def fetchone(self):
            if "FROM vc_companies" in self.last_query:
                return ("company-a",)
            if "FROM vc_search_embeddings" in self.last_query:
                return (semantic_search.MODEL, "same summary")
            return None

    class Connection:
        def cursor(self): return Cursor()

    @contextmanager
    def tenant_connection(_org, _user):
        yield Connection()

    monkeypatch.setattr(semantic_search, "tenant_connection", tenant_connection)
    monkeypatch.setattr(semantic_search, "embed", lambda *_a, **_k: pytest.fail("identical summary is already indexed"))

    result = semantic_search.index_summary(
        "org-a", "user-a", entity_type="company", entity_id="company-a",
        company_id="company-a", summary="same summary",
    )
    assert result == {"status": "already_indexed"}


def test_index_persistence_failure_after_paid_embedding_does_not_signal_auto_retry(monkeypatch):
    from contextlib import contextmanager

    call_number = 0

    class Cursor:
        last_query = ""
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def execute(self, query, _params=()):
            self.last_query = query
            if "INSERT INTO vc_search_embeddings" in query:
                raise RuntimeError("database connection lost after provider settled")
        def fetchone(self):
            return ("company-a",) if "FROM vc_companies" in self.last_query else None

    class Connection:
        def cursor(self): return Cursor()

    @contextmanager
    def tenant_connection(_org, _user):
        nonlocal call_number
        call_number += 1
        yield Connection()

    monkeypatch.setattr(semantic_search, "tenant_connection", tenant_connection)
    monkeypatch.setattr(semantic_search, "embed", lambda *_a, **_k: ([0.0] * semantic_search.DIMENSIONS, "available"))

    result = semantic_search.index_summary(
        "org-a", "user-a", entity_type="company", entity_id="company-a",
        company_id="company-a", summary="A concise profile",
    )
    assert result == {"status": "indexed_persistence_failed"}
    assert call_number == 2


def test_search_uses_lexical_fallback_without_indexed_vectors(monkeypatch):
    from contextlib import contextmanager
    _enable_embeddings(monkeypatch)

    class Cursor:
        def __init__(self): self.query = ""
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def execute(self, query, _params=()): self.query = query
        def fetchone(self): return (False,)
        def fetchall(self): return []

    cursor = Cursor()
    class Connection:
        def cursor(self): return cursor

    @contextmanager
    def tenant_connection(_org, _user):
        yield Connection()

    monkeypatch.setattr(semantic_search, "tenant_connection", tenant_connection)
    monkeypatch.setattr(semantic_search, "embed", lambda *_a, **_k: pytest.fail("no index; do not embed"))

    response = semantic_search.search("org-a", "user-a", "climate", use_embeddings=True)
    assert response == {"results": [], "mode": "lexical", "embedding_status": "no_indexed_rows"}
    assert "vc_companies" in cursor.query
    assert "e.result_json" in cursor.query
    assert "e.input_json" not in cursor.query


def test_search_without_embedding_opt_in_never_calls_provider(monkeypatch):
    from contextlib import contextmanager

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def execute(self, _query, _params=()): pass
        def fetchall(self): return []

    class Connection:
        def cursor(self): return Cursor()

    @contextmanager
    def tenant_connection(_org, _user):
        yield Connection()

    monkeypatch.setattr(semantic_search, "tenant_connection", tenant_connection)
    monkeypatch.setattr(semantic_search, "embed", lambda *_a, **_k: pytest.fail("not requested"))

    response = semantic_search.search("org-a", "user-a", "climate", use_embeddings=False)
    assert response == {"results": [], "mode": "lexical", "embedding_status": "disabled"}


def test_search_returns_vector_mode_when_tenant_index_and_query_vector_exist(monkeypatch):
    from contextlib import contextmanager

    _enable_embeddings(monkeypatch)
    call_number = 0

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def execute(self, query, _params=()): self.query = query
        def fetchone(self): return (True,)
        def fetchall(self):
            return [("company", "company-a", "company-a", "Acme", "climate storage", 0.91)]

    class Connection:
        def cursor(self): return Cursor()

    @contextmanager
    def tenant_connection(_org, _user):
        nonlocal call_number
        call_number += 1
        yield Connection()

    monkeypatch.setattr(semantic_search, "tenant_connection", tenant_connection)
    monkeypatch.setattr(semantic_search, "embed", lambda *_a, **_k: ([0.0] * semantic_search.DIMENSIONS, "available"))

    response = semantic_search.search("org-a", "user-a", "climate", use_embeddings=True)
    assert response["mode"] == "vector"
    assert response["embedding_status"] == "available"
    assert response["results"][0]["company_name"] == "Acme"
    assert call_number == 2


def test_embedding_response_size_over_limit_is_uncertain_and_keeps_reservation(monkeypatch):
    _enable_embeddings(monkeypatch)
    calls = _db_calls(monkeypatch, reserve=True)

    class Response:
        headers = {}
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def read(self, limit): return b"x" * limit

    monkeypatch.setattr(semantic_search, "urlopen", lambda *_a, **_k: Response())
    vector, status = semantic_search.embed("query", organization_id="org-a", user_id="user-a")

    assert vector is None
    assert status == "uncertain"
    settle = next(params for query, params in calls if "vc_settle_semantic_embedding_usage" in query)
    reserve = next(params for query, params in calls if "vc_reserve_semantic_embedding_usage" in query)
    assert settle[2] == reserve[2]
    assert settle[4] is True


def test_vector_literal_rejects_bad_dimension_and_non_finite_values():
    assert semantic_search._vector_literal([0.0] * semantic_search.DIMENSIONS).startswith("[0.0,")
    with pytest.raises(ValueError):
        semantic_search._vector_literal([1.0])
    with pytest.raises(ValueError):
        semantic_search._vector_literal([float("nan")] * semantic_search.DIMENSIONS)

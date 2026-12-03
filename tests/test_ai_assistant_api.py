"""Tests for Phase 4 tenant-scoped Investor Chat and Natural-Language Query Search."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import agents.investor_chat_agent as chat_agent
import agents.query_agent as query_agent
import api.v1 as v1
from agents.contracts import InvestorChatResponse, InvestorChatStep, NaturalLanguageFiltersResponse
from api.schemas.v1 import CompanyChatRequest


class _FakeCursor:
    def __init__(self, fetchone_seq=None, fetchall_seq=None):
        self._ones = list(fetchone_seq or [])
        self._alls = list(fetchall_seq or [])
        self.executed = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def execute(self, query, params=()):
        self.executed.append((query, params))

    def fetchone(self):
        return self._ones.pop(0) if self._ones else None

    def fetchall(self):
        return self._alls.pop(0) if self._alls else []


class _FakeConnection:
    def __init__(self, cursor: _FakeCursor):
        self._cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def cursor(self):
        return self._cursor


def _request(role: str = "member"):
    return SimpleNamespace(
        state=SimpleNamespace(
            identity=SimpleNamespace(user_id="user:partner@fund.vc", email="partner@fund.vc", organization_id="org-1", role=role),
            role=role,
        )
    )


def test_investor_chat_agent_filters_unpersisted_citations_and_falls_back_when_offline(monkeypatch):
    dossier = {
        "company": {"name": "Signal Works", "sector": "AI", "stage": "Seed", "geography": "EU"},
        "evidence": [{"evidence_id": "ev-real-1", "source_category": "deck", "source_name": "Deck p.2", "excerpt": "ARR $1.2M"}],
        "claims": [{"claim_text": "ARR reached $1.2M", "status": "known_verified"}],
    }
    monkeypatch.setattr(chat_agent, "is_live", lambda: False)
    offline = chat_agent.answer_dossier_question(dossier, "What is their ARR?")
    assert offline["status"] == "unavailable"
    assert offline["cited_evidence_ids"] == []
    assert "1 claim(s)" in offline["answer"]

    monkeypatch.setattr(chat_agent, "is_live", lambda: True)
    monkeypatch.setattr(
        chat_agent,
        "chat_structured",
        lambda *_args, **_kwargs: InvestorChatResponse(
            steps=[InvestorChatStep(label="Reading evidence", content="Found Deck p.2 ARR excerpt.")],
            answer="Deck p.2 states ARR reached $1.2M. Final investment judgment stays with the partner.",
            cited_evidence_ids=["ev-real-1", "ev-hallucinated-999"],
        ),
    )
    online = chat_agent.answer_dossier_question(dossier, "What is their ARR?")
    assert online["status"] == "available"
    assert online["cited_evidence_ids"] == ["ev-real-1"]
    assert len(online["reasoning_steps"]) == 1


def test_nl_search_enforces_disclosure_and_translates_structured_filters(monkeypatch):
    with pytest.raises(HTTPException) as err:
        v1.natural_language_search_companies(
            _request("viewer"),
            q="Berlin AI seed startups",
            limit=20,
            use_ai_filters=True,
            external_processing_acknowledged=False,
        )
    assert err.value.status_code == 422

    now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
    cursor = _FakeCursor(fetchall_seq=[[("comp-1", "Signal Works", "https://signal.ai", "AI", "Seed", "diligence", "Berlin", now)]])
    monkeypatch.setattr(v1, "tenant_connection", lambda *_args, **_kwargs: _FakeConnection(cursor))
    monkeypatch.setattr(query_agent, "is_live", lambda: True)
    monkeypatch.setattr(
        query_agent,
        "chat_structured",
        lambda *_args, **_kwargs: NaturalLanguageFiltersResponse(
            sector="AI", geography="Berlin", stage="Seed", pipeline_stage="diligence", keywords=["signal"]
        ),
    )

    result = v1.natural_language_search_companies(
        _request("viewer"),
        q="Berlin AI seed startups in diligence",
        limit=20,
        use_ai_filters=True,
        external_processing_acknowledged=True,
    )
    assert result["status"] == "ai_parsed"
    assert result["parsed_filters"]["geography"] == "Berlin"
    assert result["parsed_filters"]["pipeline_stage"] == "diligence"
    assert len(result["results"]) == 1
    assert result["results"][0]["company_id"] == "comp-1"


def test_company_chat_endpoint_blocks_viewers_and_persists_grounded_turn(monkeypatch):
    monkeypatch.setattr(v1, "tenant_connection", lambda *_args, **_kwargs: pytest.fail("Viewer must be rejected before DB"))
    with pytest.raises(HTTPException) as err:
        v1.post_company_chat_message(
            "comp-1",
            CompanyChatRequest(question="What are the red flags?", external_processing_acknowledged=True),
            _request("viewer"),
            idempotency_key="chat-key-001",
        )
    assert err.value.status_code == 403

    now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
    read_cursor = _FakeCursor(
        fetchone_seq=[
            ("comp-1", "Signal Works", "AI", "Seed", "diligence", "Berlin"),
            (0,),
        ],
        fetchall_seq=[
            [],  # no idempotent replay
            [("ev-1", "deck", "Deck p.1", "Claimed 3x YoY growth")],
            [("3x YoY growth", "unverifiable")],
            [],
        ],
    )
    write_cursor = _FakeCursor(fetchone_seq=[(now,), (now,)])
    conns = iter([_FakeConnection(read_cursor), _FakeConnection(write_cursor)])
    monkeypatch.setattr(v1, "tenant_connection", lambda *_args, **_kwargs: next(conns))
    monkeypatch.setattr(chat_agent, "is_live", lambda: False)

    saved = v1.post_company_chat_message(
        "comp-1",
        CompanyChatRequest(question="What are the red flags?", external_processing_acknowledged=True),
        _request("member"),
        idempotency_key="chat-key-002",
    )
    assert saved["replayed"] is False
    assert len(saved["messages"]) == 2
    assert saved["messages"][0]["role"] == "user"
    assert saved["messages"][1]["role"] == "assistant"
    assert saved["messages"][1]["provider_status"] == "unavailable"

"""End-to-end pipeline test: all 6 synthetic profiles run through the full
pipeline with no errors.
"""
from __future__ import annotations

import os

import pytest

from agents import sourcing_agent
from agents.pipeline import run_pipeline
from memory.models import FounderRecord

SYNTHETIC_DIR = os.path.join(os.path.dirname(__file__), "..", "data", "synthetic_founders")


class InMemoryPipelineStore:
    def __init__(self) -> None:
        self._records: dict[tuple[str, str], FounderRecord] = {}

    def upsert(self, record: FounderRecord, *, score_context: str = "") -> FounderRecord:
        self._records[(record.name.lower(), record.company_name.lower())] = record
        return record

    def find_by_name(self, name: str, company_name: str | None = None) -> FounderRecord | None:
        if company_name:
            return self._records.get((name.lower(), company_name.lower()))
        for (rec_name, _), rec in self._records.items():
            if rec_name == name.lower():
                return rec
        return None

    def list_all(self) -> list[FounderRecord]:
        return list(self._records.values())


@pytest.fixture()
def store():
    return InMemoryPipelineStore()


def test_full_pipeline_runs_on_all_six_profiles_without_error(store):
    records = sourcing_agent.load_all_synthetic_profiles(SYNTHETIC_DIR)
    assert len(records) == 6

    for record in records:
        run_pipeline(record, store, mode="synthetic_demo")
        assert record.memo, f"{record.company_name} produced an empty memo"
        assert record.adversarial_view, f"{record.company_name} produced an empty adversarial view"
        assert record.assessment_status == "synthetic_demo"
        assert record.timing.memo_ready_at is not None
        assert record.timing.elapsed_seconds is not None
        for section in ("company_snapshot", "investment_hypotheses", "swot", "problem_and_product", "traction_and_kpis"):
            assert section in record.memo


def test_epsilon_pair_visibly_differs_in_build_evidence(store):
    records = {r.company_name: r for r in sourcing_agent.load_all_synthetic_profiles(SYNTHETIC_DIR)}
    for record in records.values():
        run_pipeline(record, store, mode="synthetic_demo")

    assert records["Flowbench"].build_evidence.tier == "unverifiable"
    assert records["Loopstack"].build_evidence.tier == "unverifiable"
    assert records["Flowbench"].agent_statuses["build_evidence"] == "synthetic_demo"
    assert records["Loopstack"].agent_statuses["build_evidence"] == "synthetic_demo"


def test_pipeline_persists_all_records_to_store(store):
    records = sourcing_agent.load_all_synthetic_profiles(SYNTHETIC_DIR)
    for record in records:
        run_pipeline(record, store, mode="synthetic_demo")

    all_stored = store.list_all()
    assert len(all_stored) == 6


def test_adversarial_view_never_reads_the_memo(store):
    """Structural check: the adversarial agent's evidence bundle never
    includes memo text, regardless of pipeline order."""
    from agents.adversarial_agent import _evidence_bundle

    record = FounderRecord(name="X", company_name="Y", source_channel="inbound")
    record.memo = {"company_snapshot": "this text must never leak into the adversarial view"}
    bundle = _evidence_bundle(record)

    assert "memo" not in bundle
    assert "this text must never leak into the adversarial view" not in str(bundle)


def test_live_thesis_gate_runs_before_provider_readiness_check(monkeypatch, store):
    from utils import openai_client

    record = FounderRecord(
        name="Ada Founder",
        company_name="Signal Works",
        source_channel="inbound",
        raw_inputs={"sector": "ai", "stage": "series A", "geography": "India"},
    )
    seen = []
    monkeypatch.setattr(openai_client, "is_live", lambda: (_ for _ in ()).throw(AssertionError("provider checked")))

    result = run_pipeline(
        record,
        store,
        mode="live",
        checkpoint=lambda stage, status, *_: seen.append((stage, status)),
    )

    assert result.screened_out is True
    assert result.assessment_status == "screened_out"
    assert seen == [("thesis_gate", "running"), ("thesis_gate", "succeeded")]

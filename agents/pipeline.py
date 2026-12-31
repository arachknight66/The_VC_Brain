"""Multi-agent startup evaluation pipeline."""
from __future__ import annotations

import time
from typing import Callable, Protocol

from agents import (
    adversarial_agent,
    build_evidence_agent,
    cold_start_agent,
    deck_reading,
    entity_resolution_agent,
    founder_axis_agent,
    idea_vs_market_agent,
    linkedin_agent,
    market_axis_agent,
    memo_agent,
    thesis_matching_agent,
    trust_score_agent,
)
from memory.models import FounderRecord, now_iso
from memory.scoring import compute_founder_score
from utils import openai_client
from utils.runtime_mode import use_runtime_mode


class PipelineStore(Protocol):
    def upsert(self, record: FounderRecord, *, score_context: str = "") -> object: ...
    def find_by_name(self, name: str, company_name: str | None = None) -> FounderRecord | None: ...


def run_pipeline(
    record: FounderRecord,
    store: PipelineStore,
    *,
    mode: str = "live",
    completed_stages: set[str] | None = None,
    checkpoint: Callable[[str, str, FounderRecord, str | None], None] | None = None,
    started_at_monotonic: float | None = None,
) -> FounderRecord:
    """Run live analysis or explicitly labeled deterministic synthetic demo.

    Live work never turns a missing model response into heuristic investment
    scores. Synthetic demo mode uses local placeholders and is never selected
    by an API request.
    """
    if mode not in {"live", "synthetic_demo"}:
        raise ValueError("mode must be 'live' or 'synthetic_demo'")

    started_at = started_at_monotonic if started_at_monotonic is not None else time.monotonic()
    completed = completed_stages or set()

    def persist(context: str) -> FounderRecord:
        record.timing.elapsed_seconds = round(time.monotonic() - started_at, 4)
        record.timing.stage_duration_total_seconds = round(sum(record.timing.stage_timings.values()), 4)
        store.upsert(record, score_context=context)
        return record

    def run_stage(stage_key: str, agent) -> None:
        if stage_key in completed:
            return
        if checkpoint:
            checkpoint(stage_key, "running", record, None)
        agent.run(record)
        if checkpoint:
            status_keys = {
                "linkedin": "linkedin_evidence",
                "market_axis": "market_axis",
                "build_evidence": "build_evidence",
                "trust_score": "trust_score",
                "adversarial": "adversarial_review",
                "memo": "memo_generation",
            }
            axis_keys = {"founder_axis": "founder", "idea_vs_market": "idea_vs_market"}
            stage_status = "succeeded"
            provider_status = record.agent_statuses.get(status_keys.get(stage_key, ""))
            if provider_status in {"partial", "unavailable"}:
                stage_status = "partial"
            # Without a model answer only lines with the same label were compared. The memo
            # says so, and the run goes on.
            if stage_key == "deck_reading" and record.deck_reading.get("status") == "unavailable":
                stage_status = "partial"
            axis_key = axis_keys.get(stage_key)
            if axis_key and (record.axis_scores.get(axis_key) is None or record.axis_scores[axis_key].status != "available"):
                stage_status = "partial"
            checkpoint(stage_key, stage_status, record, "provider_unavailable" if stage_status == "partial" else None)

    with use_runtime_mode(mode):
        record.assessment_status = "synthetic_demo" if mode == "synthetic_demo" else "running"
        run_stage("thesis_gate", thesis_matching_agent)

        if record.screened_out:
            record.assessment_status = "screened_out"
            return persist("screened_out_at_thesis_match")

        # Identity resolution is a local consistency check. It runs after the
        # cheap thesis gate and before any founder scoring or external lookup.
        run_stage("entity_resolution", entity_resolution_agent)

        if mode == "live" and not openai_client.is_live():
            record.assessment_status = "unavailable"
            record.agent_statuses["model_assessment"] = "unavailable"
            return persist("live assessment unavailable: AI provider is not configured")

        run_stage("linkedin", linkedin_agent)

        run_stage("cold_start", cold_start_agent)
        run_stage("deck_reading", deck_reading)
        run_stage("founder_axis", founder_axis_agent)
        run_stage("market_axis", market_axis_agent)
        run_stage("idea_vs_market", idea_vs_market_agent)
        run_stage("build_evidence", build_evidence_agent)
        run_stage("trust_score", trust_score_agent)

        if mode == "live":
            unavailable_axis = any(
                record.axis_scores.get(axis) is None or record.axis_scores[axis].status != "available"
                for axis in ("founder", "market", "idea_vs_market")
            )
            incomplete_stages = any(
                status in {"partial", "unavailable"}
                for status in record.agent_statuses.values()
            )
            if unavailable_axis or incomplete_stages:
                record.assessment_status = "partial"
                return persist("live assessment partial: one or more evidence providers failed")

        run_stage("adversarial", adversarial_agent)
        if mode == "live" and record.agent_statuses.get("adversarial_review") != "succeeded":
            record.assessment_status = "partial"
            return persist("live assessment partial: adversarial review unavailable")

        if "composite_score" not in completed:
            if checkpoint:
                checkpoint("composite_score", "running", record, None)
            previous = store.find_by_name(record.name, record.company_name)
            compute_founder_score(record, previous_value=previous.founder_score.value if previous else None)
            if checkpoint:
                checkpoint("composite_score", "succeeded", record, None)

        run_stage("memo", memo_agent)
        if mode == "live" and record.agent_statuses.get("memo_generation") != "succeeded":
            record.assessment_status = "partial"
            return persist("live assessment partial: memo generation unavailable")

        record.timing.memo_ready_at = now_iso()
        record.assessment_status = "synthetic_demo" if mode == "synthetic_demo" else "succeeded"

        return persist(f"{mode} pipeline run")

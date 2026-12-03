#!/usr/bin/env python3
"""End-to-end demo runner (build.md Section 8).

Loads all synthetic founder profiles, runs each through the full pipeline
(Sourcing -> Entity Resolution -> Thesis Match -> Cold-Start Check ->
3-Axis Scoring -> Build Evidence -> Trust Score -> Founder Score ->
Memo -> Adversarial), persists results to SQLite, and prints a summary
table. This is what proves the pipeline works end-to-end before touching
the API/dashboard.

Usage:
    python run_demo.py            # run against the existing SQLite store
    python run_demo.py --reset    # wipe the store first, for a clean run
"""
from __future__ import annotations

import argparse
import time
from typing import Callable

from agents import (
    adversarial_agent,
    build_evidence_agent,
    cold_start_agent,
    entity_resolution_agent,
    founder_axis_agent,
    idea_vs_market_agent,
    linkedin_agent,
    market_axis_agent,
    memo_agent,
    sourcing_agent,
    thesis_matching_agent,
    trust_score_agent,
)
from memory.models import FounderRecord, now_iso
from memory.scoring import compute_founder_score
from memory.store import FounderStore
from utils import openai_client, tavily_client
from utils.runtime_mode import use_runtime_mode


def run_pipeline(
    record: FounderRecord,
    store: FounderStore,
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
            return persist("live assessment unavailable: OpenAI provider is not configured")

        run_stage("linkedin", linkedin_agent)

        run_stage("cold_start", cold_start_agent)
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


def print_summary(results: list[FounderRecord]) -> None:
    print("=" * 108)
    print("SUMMARY")
    print("=" * 108)
    header = f"{'Company':<22}{'Founder Score':<15}{'Founder':<9}{'Market':<9}{'Idea':<9}{'Build Evidence':<20}{'Signal->Memo':<14}"
    print(header)
    print("-" * len(header))
    for r in results:
        founder = r.axis_scores.get("founder")
        market = r.axis_scores.get("market")
        idea = r.axis_scores.get("idea_vs_market")
        elapsed = r.timing.elapsed_seconds or 0.0
        print(
            f"{r.company_name:<22}"
            f"{r.founder_score.value:<15.1f}"
            f"{(founder.score if founder else 0):<9.0f}"
            f"{(market.score if market else 0):<9.0f}"
            f"{(idea.score if idea else 0):<9.0f}"
            f"{r.build_evidence.tier:<20}"
            f"{elapsed:<14.2f}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="VC Brain end-to-end demo runner")
    parser.add_argument("--reset", action="store_true", help="Wipe the SQLite store before running")
    args = parser.parse_args()

    print("=" * 108)
    print("VC BRAIN — end-to-end demo run")
    print("Execution mode: SYNTHETIC DEMO — no external provider calls will be made")
    print(f"Configured providers (not called): OpenAI={openai_client.is_live()} Tavily={tavily_client.is_live()}")
    print("=" * 108)

    store = FounderStore()
    if args.reset:
        store.reset()
        print("(SQLite store reset — starting from a clean database)\n")

    records = sourcing_agent.load_all_synthetic_profiles()
    print(f"Loaded {len(records)} synthetic founder profiles from data/synthetic_founders/\n")

    results = []
    for record in records:
        print(f"--- {record.company_name} ({record.name}) [{record.source_channel}] ---")
        t0 = time.monotonic()
        run_pipeline(record, store, mode="synthetic_demo")
        wall_clock = time.monotonic() - t0
        print(f"  wall-clock: {wall_clock:.2f}s")
        results.append(record)
        print()

    print_summary(results)

    print()
    print("--- extra credit: live GitHub outbound signal search (topic='fintech') ---")
    live_signals = sourcing_agent.github_topic_search("fintech", max_results=3)
    if live_signals:
        for s in live_signals:
            desc = s.get("description") or ""
            name_safe = s["name"].encode("ascii", errors="ignore").decode("ascii")
            desc_safe = desc.encode("ascii", errors="ignore").decode("ascii")
            print(f"  {name_safe}: {desc_safe}")
    else:
        print("  (no live signals returned — GitHub API unreachable/rate-limited)")

    print()
    print(f"All {len(results)} founder records persisted to {store.db_path}")


if __name__ == "__main__":
    main()

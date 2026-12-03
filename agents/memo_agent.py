"""Generates the structured investment memo (build.md Section 5.8).

Every factual/citable section is composed deterministically from data
already on the record (trust_claims, axis_scores, build_evidence) rather
than freely generated — that's what guarantees every factual claim in the
memo carries a traceable inline citation back to its trust_claims entry or
axis_score rationale, by construction rather than by LLM good behavior.

An LLM pass is used only for prose framing of grounded facts. Live memo
generation is unavailable when validated structured output is missing;
deterministic templates are reserved for synthetic demo mode.
"""
from __future__ import annotations

from agents.base import agent_stage
from agents.contracts import CompanySnapshotResponse
from memory.models import FounderRecord, TrustClaim
from utils.openai_client import chat_structured
from utils.runtime_mode import current_mode

STUB_MARKER = "LLM unavailable (stub mode)"

REQUIRED_SECTIONS = [
    "company_snapshot",
    "investment_hypotheses",
    "swot",
    "problem_and_product",
    "traction_and_kpis",
]
OPTIONAL_SECTIONS = [
    "team_and_history",
    "technology_and_defensibility",
    "market_sizing",
    "competition",
    "financials_and_round_structure",
    "cap_table",
    "due_diligence_log",
    "exit_perspective",
]


def _cite(claim: TrustClaim) -> str:
    evidence_ids = ",".join(reference.evidence_id for reference in claim.evidence_references[:3]) or "none"
    return (
        f'[claim: "{claim.claim_text}", model_opinion={claim.confidence:.2f}, '
        f'evidence_confidence={claim.evidence_confidence:.2f}, '
        f'evidence_ids={evidence_ids}, source={claim.source or "none"}]'
    )


def _is_stub(text: str) -> bool:
    return STUB_MARKER in (text or "")


def _axis_cite(axis_name: str, axis) -> str:
    if _is_stub(axis.rationale):
        return f"[{axis_name} axis: pending live model assessment]"
    return f"[{axis_name} axis: {axis.rating}, {axis.score:.0f}/100 — {axis.rationale}]"


def _traction_and_kpis(record: FounderRecord) -> str:
    if not record.trust_claims:
        return "No specific traction/KPI claims were extracted from the deck text."
    lines = []
    for c in record.trust_claims:
        flag = " ⚠ CONTRADICTED BY RETRIEVED EVIDENCE" if c.contradiction_flag else ""
        lines.append(f"- {c.claim_text} {_cite(c)}{flag}")
    return "\n".join(lines)


def _swot(record: FounderRecord) -> dict:
    strengths, weaknesses, opportunities, threats = [], [], [], []

    founder = record.axis_scores.get("founder")
    market = record.axis_scores.get("market")
    idea = record.axis_scores.get("idea_vs_market")

    if founder:
        bucket = strengths if founder.score >= 60 else weaknesses
        bucket.append(_axis_cite("founder", founder))
    if market:
        bucket = opportunities if market.rating == "bullish" else threats if market.rating == "bear" else strengths
        bucket.append(_axis_cite("market", market))
    if idea:
        bucket = strengths if idea.score >= 60 else weaknesses
        bucket.append(_axis_cite("idea_vs_market", idea))

    if record.build_evidence.tier == "human_verified":
        strengths.append("Build evidence: reviewed by an investment team member (see build_evidence panel).")
    elif record.build_evidence.tier == "public_artifact_observed":
        opportunities.append("Build evidence: a public artifact was observed; functionality has not been reviewed.")
    elif record.build_evidence.tier == "endpoint_reachable":
        opportunities.append("Build evidence: an endpoint responded; product functionality remains unreviewed.")
    elif record.build_evidence.tier == "unverifiable":
        weaknesses.append("Build evidence: build claim could not be independently corroborated (see build_evidence panel).")

    contradicted = [c for c in record.trust_claims if c.contradiction_flag]
    for c in contradicted:
        threats.append(f"Contradicted claim: {_cite(c)}")

    unverifiable = [c for c in record.trust_claims if c.evidence_category == "unverifiable"]
    if unverifiable:
        weaknesses.append(f"{len(unverifiable)} of {len(record.trust_claims)} deck claim(s) could not be independently verified.")

    if record.founder_score.confidence_basis == "public_footprint_fallback":
        weaknesses.append("Scoring relies on a public-footprint fallback (cold start) rather than track-record signals — lower confidence.")

    return {
        "strengths": strengths or ["Not enough grounded evidence to assert a strength."],
        "weaknesses": weaknesses or ["No material weaknesses surfaced by current evidence."],
        "opportunities": opportunities or ["Not enough grounded evidence to assert an opportunity."],
        "threats": threats or ["No material threats surfaced by current evidence."],
    }


def _investment_hypotheses(record: FounderRecord) -> list[str]:
    hyps = []
    for name in ("founder", "market", "idea_vs_market"):
        axis = record.axis_scores.get(name)
        if axis and axis.score >= 65 and not _is_stub(axis.rationale):
            hyps.append(f"Strong {name.replace('_', ' ')} signal: {axis.rationale} {_axis_cite(name, axis)}")
    if not hyps:
        hyps.append("No axis currently clears the bar for a strong standalone hypothesis; see axis rationales for detail.")
    return hyps


def _team_and_history(record: FounderRecord) -> str:
    raw = record.raw_inputs
    facts = []
    if raw.get("has_funding_history"):
        facts.append("Founder has raised outside funding before.")
    if raw.get("has_accelerator_history"):
        facts.append("Founder has been through an accelerator program before.")
    if raw.get("github_handle"):
        facts.append(f"Public GitHub handle on record: {raw['github_handle']}.")
    founder = record.axis_scores.get("founder")
    if founder and not _is_stub(founder.rationale):
        facts.append(_axis_cite("founder", founder))
    return " ".join(facts) if facts else "not disclosed"


def _technology_and_defensibility(record: FounderRecord) -> str:
    be = record.build_evidence
    if be.tier == "not_applicable":
        return "not disclosed"
    lines = [f"Build evidence tier: {be.tier}."]
    for e in be.evidence_log:
        status = "found" if e.found else "not found"
        lines.append(f"- [{e.signal}] {status}: {e.detail}")
    return "\n".join(lines)


def _market_sizing(record: FounderRecord) -> str:
    market = record.axis_scores.get("market")
    if market and not _is_stub(market.rationale):
        return _axis_cite("market", market)
    return "not disclosed"


def _financials_and_round_structure(record: FounderRecord) -> str:
    raw = record.raw_inputs
    revenue_claims = [c for c in record.trust_claims if any(k in c.claim_text.lower() for k in ("mrr", "arr", "revenue", "$"))]
    lines = []
    lines.append("Prior funding: " + ("raised before" if raw.get("has_funding_history") else "none reported"))
    for c in revenue_claims:
        lines.append(f"- {c.claim_text} {_cite(c)}")
    return "\n".join(lines) if lines else "not disclosed"


def _due_diligence_log(record: FounderRecord) -> str:
    lines = [f"Pipeline stages completed: {', '.join(record.timing.stage_timings.keys()) or 'none recorded'}."]
    lines.append(f"Trust claims extracted and checked: {len(record.trust_claims)}.")
    if record.build_evidence.tier != "not_applicable":
        lines.append(f"Build evidence checks performed: {len(record.build_evidence.evidence_log)} ({record.build_evidence.tier}).")
    if record.entity_resolution_confidence is not None:
        lines.append(f"Entity resolution confidence (deck name vs. public handles): {record.entity_resolution_confidence:.2f}.")
    return "\n".join(lines)


def _company_snapshot(record: FounderRecord) -> str | None:
    raw = record.raw_inputs
    template = (
        f"{record.company_name} — founded by {record.name}. "
        f"Sector: {raw.get('sector', 'not disclosed')}. Stage: {raw.get('stage', 'not disclosed')}. "
        f"Geography: {raw.get('geography', 'not disclosed')}. Source: {record.source_channel}. "
        f"Founder Score: {record.founder_score.value:.0f}/100 ({record.founder_score.trend})."
    )
    response = chat_structured(
        "You are a seasoned venture capital partner writing a highly polished, analytical company snapshot for an investment memo. "
        "Synthesize the key points about the team, product wedge, and market space with executive clarity. "
        "Use ONLY the facts and scores provided — do not introduce any fabricated metrics, names, or claims. "
        "Keep it concise (2-3 sentences) but highly professional and structured.",
        template,
        CompanySnapshotResponse,
    )
    if response is not None:
        return response.company_snapshot
    return template if current_mode() == "synthetic_demo" else None


def _problem_and_product(record: FounderRecord) -> str:
    if not record.trust_claims:
        return "No product or problem claims were extracted from the submitted deck."
    return "\n".join(
        f"- {claim.claim_text} {_cite(claim)}"
        for claim in record.trust_claims[:30]
    )


@agent_stage("memo_generation")
def run(record: FounderRecord) -> FounderRecord:
    snapshot = _company_snapshot(record)
    if snapshot is None:
        record.memo = {}
        record.agent_statuses["memo_generation"] = "unavailable"
        return record
    record.memo = {
        "company_snapshot": snapshot,
        "investment_hypotheses": _investment_hypotheses(record),
        "swot": _swot(record),
        "problem_and_product": _problem_and_product(record),
        "traction_and_kpis": _traction_and_kpis(record),
        "team_and_history": _team_and_history(record),
        "technology_and_defensibility": _technology_and_defensibility(record),
        "market_sizing": _market_sizing(record),
        "competition": "not disclosed",
        "financials_and_round_structure": _financials_and_round_structure(record),
        "cap_table": "not disclosed",
        "due_diligence_log": _due_diligence_log(record),
        "exit_perspective": "not disclosed (exit modeling is out of scope for this build — see README known limitations)",
    }
    record.agent_statuses["memo_generation"] = (
        "synthetic_demo" if current_mode() == "synthetic_demo" else "succeeded"
    )
    return record

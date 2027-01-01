"""Generates the structured investment memo (build.md Section 5.8).

Every factual/citable section is composed deterministically from data
already on the record (trust_claims, axis_scores, build_evidence) rather
than freely generated. Every deck statement is quoted with its page and with what
was found about it, and every model opinion is labelled as one, by construction
rather than by LLM good behavior.

An LLM pass is used only for prose framing of grounded facts. Live memo
generation is unavailable when validated structured output is missing;
deterministic templates are reserved for synthetic demo mode.
"""
from __future__ import annotations

from agents.base import agent_stage
from agents.contracts import CompanySnapshotResponse
from agents.deck_reading import disputing_passage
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


def _place(page: int | None) -> str:
    return f"deck, page {page}" if page else "deck"


def _claim_line(claim: TrustClaim, record: FounderRecord) -> str:
    """One claim with where it came from and what was found about it."""
    if claim.contradiction_flag:
        finding = f"⚠ CONTRADICTED BY RETRIEVED EVIDENCE: {claim.source or 'source not stored'}"
    elif claim.evidence_category == "known_verified":
        finding = f"supported by {claim.source or 'source not stored'}"
    elif claim.evidence_category == "statistical_association":
        finding = f"consistent with {claim.source or 'source not stored'}, not confirmed"
    else:
        finding = "no independent source found"
    other = disputing_passage(record, claim.claim_text)
    if other:
        place = f" on page {other['page']}" if other["page"] else ""
        finding = f"⚠ disputed: the deck also says \"{other['text']}\"{place}; {finding}"
    return f"- {claim.claim_text} ({_place(claim.source_page_number)}; {finding})"


def _passages(record: FounderRecord, *sections: str) -> list[str]:
    lines: list[str] = []
    for section in sections:
        for passage in record.deck_reading.get(section, []):
            line = f"- {passage['text']} ({_place(passage['page'])})"
            if line not in lines:
                lines.append(line)
    return lines


def _conflict_lines(record: FounderRecord) -> list[str]:
    lines = []
    for conflict in record.deck_reading.get("conflicts", []):
        first, second = conflict["first"], conflict["second"]
        lines.append(
            f"The deck disagrees with itself on {conflict['topic']}: \"{first['text']}\" ({_place(first['page'])}) "
            f"and \"{second['text']}\" ({_place(second['page'])}). Ask the founder which is right."
        )
    return lines


def _not_in_deck(record: FounderRecord, subject: str) -> str:
    if record.deck_reading.get("status") != "available":
        return "Not assessed: the deck could not be read for this section."
    return f"No statement about {subject} was found in the deck."


def _is_stub(text: str) -> bool:
    return STUB_MARKER in (text or "")


def _axis_label(axis_name: str, axis) -> str:
    if _is_stub(axis.rationale):
        return f"{axis_name}: pending live model assessment"
    return f"{axis_name}: {axis.rating.replace('_', ' ')}, {axis.score:.0f}/100"


def _axis_text(axis_name: str, axis) -> str:
    """The model's reasoning. Each one is printed in full in a single section of the memo."""
    return f"{_axis_label(axis_name, axis)}. Model assessment: {axis.rationale}"


def _traction_and_kpis(record: FounderRecord) -> str:
    if not record.trust_claims:
        return "No specific traction/KPI claims were extracted from the deck text."
    return "\n".join(_claim_line(claim, record) for claim in record.trust_claims)


def _swot(record: FounderRecord) -> dict:
    strengths, weaknesses, opportunities = [], [], []
    threats = _conflict_lines(record)

    founder = record.axis_scores.get("founder")
    market = record.axis_scores.get("market")
    idea = record.axis_scores.get("idea_vs_market")

    if founder:
        (strengths if founder.score >= 60 else weaknesses).append(_axis_label("Founder", founder))
    # A neutral market is neither a strength nor a threat; its reasoning is under market sizing.
    if market and market.rating == "bullish":
        opportunities.append(_axis_label("Market", market))
    elif market and market.rating == "bear":
        threats.append(_axis_label("Market", market))
    if idea:
        (strengths if idea.score >= 60 else weaknesses).append(_axis_label("Idea against market", idea))

    if record.build_evidence.tier == "human_verified":
        strengths.append("Build evidence: reviewed by an investment team member (see build_evidence panel).")
    elif record.build_evidence.tier == "public_artifact_observed":
        opportunities.append("Build evidence: a public artifact was observed; functionality has not been reviewed.")
    elif record.build_evidence.tier == "endpoint_reachable":
        opportunities.append("Build evidence: an endpoint responded; product functionality remains unreviewed.")
    elif record.build_evidence.tier == "unverifiable":
        weaknesses.append("Build evidence: build claim could not be independently corroborated (see build_evidence panel).")

    threats.extend(
        _claim_line(claim, record).removeprefix("- ") for claim in record.trust_claims if claim.contradiction_flag
    )
    threats.extend(f"Adversarial review: {risk}" for risk in record.adversarial_view.get("key_risks", [])[:5])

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
    for name, label in (("founder", "Founder"), ("market", "Market")):
        axis = record.axis_scores.get(name)
        if axis and axis.score >= 65 and not _is_stub(axis.rationale):
            section = "Team And History" if name == "founder" else "Market Sizing"
            hyps.append(f"{_axis_label(label, axis)}. The reasoning is under {section}.")
    idea = record.axis_scores.get("idea_vs_market")
    if idea and not _is_stub(idea.rationale):
        hyps.append(_axis_text("Idea against market", idea))
    return hyps or ["No axis currently clears the bar for a strong standalone hypothesis; see axis rationales for detail."]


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
        facts.append(_axis_text("Founder", founder))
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
    lines = _passages(record, "market")
    market = record.axis_scores.get("market")
    if market and not _is_stub(market.rationale):
        lines.append(("\n" if lines else "") + _axis_text("Market", market))
    return "\n".join(lines) or _not_in_deck(record, "market size")


def _competition(record: FounderRecord) -> str:
    return "\n".join(_passages(record, "competition")) or _not_in_deck(record, "competitors")


def _financials_and_round_structure(record: FounderRecord) -> str:
    lines = _conflict_lines(record)
    lines = [f"- ⚠ {line}" for line in lines]
    lines.append("- Prior funding: " + ("raised before" if record.raw_inputs.get("has_funding_history") else "none reported"))
    passages = _passages(record, "financials")
    lines.extend(passages or [
        _claim_line(claim, record) for claim in record.trust_claims
        if any(word in claim.claim_text.lower() for word in ("mrr", "arr", "revenue", "$"))
    ])
    return "\n".join(lines)


def _due_diligence_log(record: FounderRecord) -> str:
    lines = [f"Pipeline stages completed: {', '.join(record.timing.stage_timings.keys()) or 'none recorded'}."]
    lines.append(f"Trust claims extracted and checked: {len(record.trust_claims)}.")
    if record.deck_reading:
        scope = "" if record.deck_reading.get("status") == "available" else " (only lines with the same label were compared)"
        lines.append(f"Places where the deck disagrees with itself: {len(record.deck_reading.get('conflicts', []))}{scope}.")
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
        f"Founder Score: {record.founder_score.value:.0f}/100"
        + (f" ({record.founder_score.trend_note})." if record.founder_score.trend_note else ".")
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
    passages = _passages(record, "problem", "product")
    if passages:
        return "\n".join(passages)
    if not record.trust_claims:
        return "No product or problem claims were extracted from the submitted deck."
    return _not_in_deck(record, "the problem or the product")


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
        "competition": _competition(record),
        "financials_and_round_structure": _financials_and_round_structure(record),
        "cap_table": "Not assessed by this evaluation.",
        "due_diligence_log": _due_diligence_log(record),
        "exit_perspective": "Not assessed by this evaluation.",
    }
    record.agent_statuses["memo_generation"] = (
        "synthetic_demo" if current_mode() == "synthetic_demo" else "succeeded"
    )
    return record

"""Genuinely independent Adversarial Agent (build.md Section 5.7).

Critical constraint: this agent must never see the memo agent's generated
text or reasoning — only the same raw evidence (trust_claims, axis_scores,
deck_reading, build_evidence, raw_inputs) the memo agent had access to. Independence is
enforced structurally, not just by convention: `_evidence_bundle()` below
builds a redacted view of the record that excludes `record.memo` entirely,
and every function in this module only ever touches that bundle.
"""
from __future__ import annotations

import json

from agents.base import UNTRUSTED_DATA_NOTICE, agent_stage, sanitize_untrusted_text
from agents.contracts import AdversarialReviewResponse
from memory.models import FounderRecord
from utils.openai_client import chat_structured
from utils.runtime_mode import current_mode

SYSTEM_PROMPT = f"""You are an adversarial venture capital due-diligence analyst. Your sole job is to construct the strongest possible case AGAINST investing in this company, using ONLY the raw evidence provided. You must not assume or fabricate any bull-case narratives.

{UNTRUSTED_DATA_NOTICE}

Focus your bear case on standard early-stage failure modes:
1. Platform & Incumbent Dependency: Is the company building a product that incumbents or foundational model providers (e.g. OpenAI, Google, AWS) can easily release as a minor feature update, leaving them with no defensibility?
2. CAC/LTV & Distribution Bottlenecks: Is there a viable, cost-effective way to acquire customers at scale, or will customer acquisition costs (CAC) quickly outpace customer lifetime value (LTV)?
3. Scale & Capital Intensity: Does this business require excessive capital infusion to scale relative to its actual margin potential?
4. Team/Founder Key-Person Risk: Is the operation overly dependent on one person without structural support, or is there a critical capability gap (e.g. no technical builder)?

Be maximally critical about contradicted claims and patterns of founder overstatement. "Unverifiable" means that no public source was found either way, which is normal for an early company. List such a claim as an open question to check, never as evidence that it is false. \
"deck_conflicts" holds passages where the deck disagrees with itself. Name each one as an unresolved red flag.

Respond ONLY with a JSON object:
{{
  "bear_case_summary": "<2-3 sentence thesis outlining the core structural reason why this company is likely to fail>",
  "key_risks": ["risk 1 (focus on GTM, defensibility, or execution)", "risk 2", ...],
  "unresolved_red_flags": ["red flag 1 (citing the specific contradicted evidence)", ...],
  "what_would_change_my_mind": "<1-2 sentences stating exactly what hard, verifiable evidence would invalidate this bear case>"
}}"""


def _evidence_bundle(record: FounderRecord) -> dict:
    """Redacted view of the record: raw evidence only, never record.memo."""
    filtered_raw_inputs = {
        k: v
        for k, v in (record.raw_inputs or {}).items()
        if not k.startswith("_") and k != "deck_images"
    }
    # The prompt is cut to a fixed length. Checked evidence comes first and the deck
    # last, so a long deck loses its own tail and never the evidence.
    return {
        "company_name": record.company_name,
        "axis_scores": {k: v.to_dict() for k, v in record.axis_scores.items()},
        "deck_conflicts": record.deck_reading.get("conflicts", []),
        "trust_claims": [c.to_dict() for c in record.trust_claims],
        "build_evidence": record.build_evidence.to_dict(),
        "entity_resolution_confidence": record.entity_resolution_confidence,
        "raw_inputs": filtered_raw_inputs,
    }


def _stub_bear_case(bundle: dict) -> dict:
    """Offline fallback — used only when the LLM is unavailable. Deterministic,
    built from the same redacted evidence bundle, never from the memo.
    """
    risks: list[str] = []
    red_flags: list[str] = []

    for conflict in bundle["deck_conflicts"]:
        red_flags.append(
            f'The deck disagrees with itself on {conflict["topic"]}: '
            f'"{conflict["first"]["text"]}" and "{conflict["second"]["text"]}"'
        )

    for claim in bundle["trust_claims"]:
        if claim["contradiction_flag"]:
            red_flags.append(f'Contradicted claim: "{claim["claim_text"]}" (source: {claim["source"] or "none"})')
        elif claim["evidence_category"] == "unverifiable":
            risks.append(f'Open question, no public source found either way: "{claim["claim_text"]}"')

    for axis_name, axis in bundle["axis_scores"].items():
        if axis.get("score", 100) < 55:
            risks.append(f"{axis_name} axis scored weak ({axis.get('score', 0):.0f}/100): {axis.get('rating')}")

    be = bundle["build_evidence"]
    if be["tier"] == "unverifiable":
        risks.append("Open question: no public signal was found for the build claim, either way.")
    elif be["tier"] == "public_artifact_observed":
        risks.append("A public build artifact was observed, but no human product review is recorded.")
    elif be["tier"] == "endpoint_reachable":
        risks.append("An endpoint responded, but that does not establish product functionality.")

    conf = bundle.get("entity_resolution_confidence")
    if conf is not None and conf < 0.55:
        red_flags.append(f"Entity resolution confidence is low ({conf:.2f}) — deck identity may not match public handles.")

    if not risks and not red_flags:
        risks.append("No strong red flags surfaced by current evidence, but evidence coverage itself is thin — treat scores as provisional.")

    return {
        "bear_case_summary": (
            "[stub mode] Evidence-only bear case assembled without a live LLM call: "
            "see key_risks and unresolved_red_flags for the specific unresolved items."
        ),
        "key_risks": risks,
        "unresolved_red_flags": red_flags or ["None identified from current evidence."],
        "what_would_change_my_mind": "Independent corroboration of currently unverifiable claims and build evidence.",
    }


@agent_stage("adversarial_review")
def run(record: FounderRecord) -> FounderRecord:
    bundle = _evidence_bundle(record)
    prompt_payload = f"<untrusted_founder_input>\n{sanitize_untrusted_text(json.dumps(bundle, indent=2), 16000)}\n</untrusted_founder_input>"
    response = chat_structured(SYSTEM_PROMPT, prompt_payload, AdversarialReviewResponse)
    data = response.model_dump() if response is not None else None

    if not data and current_mode() == "synthetic_demo":
        data = _stub_bear_case(bundle)
    if not data:
        record.adversarial_view = {
            "bear_case_summary": "Adversarial review unavailable: no validated model response was produced.",
            "key_risks": [],
            "unresolved_red_flags": [],
            "what_would_change_my_mind": "Retry the adversarial review after the model provider recovers.",
        }
        record.agent_statuses["adversarial_review"] = "unavailable"
        return record

    record.adversarial_view = {
        "bear_case_summary": data.get("bear_case_summary", ""),
        "key_risks": data.get("key_risks", []),
        "unresolved_red_flags": data.get("unresolved_red_flags", []),
        "what_would_change_my_mind": data.get("what_would_change_my_mind", ""),
    }
    record.agent_statuses["adversarial_review"] = (
        "synthetic_demo" if current_mode() == "synthetic_demo" else "succeeded"
    )
    return record

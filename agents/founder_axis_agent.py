"""Independent axis 1/3: founder/team strength.

A standalone OpenAI call with its own prompt — deliberately not combined
with the market or idea-vs-market calls, so the three axes cannot share a
reasoning chain (build.md Section 5.5).
"""
from __future__ import annotations

from agents.base import DISPUTED_FIGURES_NOTICE, UNTRUSTED_DATA_NOTICE, agent_stage, axis_score_from_llm, sanitize_untrusted_text
from agents.contracts import FounderAxisAssessmentResponse
from agents.deck_reading import conflicts_for_prompt
from memory.models import FounderRecord
from utils.openai_client import chat_structured

SYSTEM_PROMPT = f"""You are a highly analytical, skeptical venture capital analyst assessing ONLY the founder/team's strength as operators and builders. Do not let a good market or a clever product idea inflate this score.

{UNTRUSTED_DATA_NOTICE}

{DISPUTED_FIGURES_NOTICE}

Evaluate the founder and team using the following rubric:
1. Technical vs. Commercial Balance: Does the team possess the skills to both build the product and acquire customers? Are they builders or just coordinators?
2. Domain Expertise & Insights: Do the founders have deep domain knowledge, prior relevant work experience, or a unique insight into the problem space?
3. Execution Velocity: What is their historical speed of delivery? Cite evidence of rapid building (e.g. GitHub repos, hackathon wins), prior accelerator selection (like YC), or prior successful startup launches.
4. Coachability & Resilience: Is there evidence of adaptability, persistence, clear-eyed focus, and openness to feedback in their track record or presentation?

Be willing to give a low score to a weak or unproven founder even if the pitch is polished. Cite specific evidence from the input (such as GitHub activity, LinkedIn profile, or funding history).

Respond ONLY with a JSON object:
{{
  "score": <0-100 number representing team strength>,
  "rating": <one of "exceptional", "strong", "solid", "weak", "red_flag">,
  "trend": <one of "improving", "stable", "declining">,
  "rationale": <2-3 sentences citing specific team execution evidence and track record signals>
}}"""


def _heuristic_founder_fallback(record: FounderRecord) -> tuple[str, float, str]:
    raw = record.raw_inputs or {}
    deck = (raw.get("deck_text") or "").lower()
    score = 48.0
    signals = []
    if raw.get("github_handle"):
        score += 12.0
        signals.append(f"GitHub handle ({raw.get('github_handle')})")
    if raw.get("has_funding_history"):
        score += 12.0
        signals.append("prior funding track record")
    if raw.get("has_accelerator_history"):
        score += 12.0
        signals.append("accelerator alumni")
    if any(k in deck for k in ("stripe", "datadog", "founding engineer", "led infrastructure", "backend engineer")):
        score += 8.0
        signals.append("relevant operator pedigree in deck")
    if record.entity_resolution_confidence is not None and record.entity_resolution_confidence < 0.55:
        score -= 15.0
        signals.append("low entity-resolution match")
    score = max(20.0, min(95.0, score))
    rating = "strong" if score >= 75 else "solid" if score >= 55 else "weak"
    summary = ", ".join(signals) if signals else "no verified prior funding, accelerator, or GitHub signals"
    return (
        rating,
        score,
        f"LLM unavailable (stub mode) — heuristic founder score ({score:.0f}/100) derived from: {summary}.",
    )


@agent_stage("founder_axis_scoring")
def run(record: FounderRecord) -> FounderRecord:
    raw = record.raw_inputs
    user_prompt = f"""<untrusted_founder_input>
Founder name: {sanitize_untrusted_text(record.name, 200)}
Company: {sanitize_untrusted_text(record.company_name, 200)}
Entity resolution confidence (does the deck name match public handles?): {record.entity_resolution_confidence}
GitHub handle: {sanitize_untrusted_text(str(raw.get('github_handle')), 200)}
LinkedIn: {sanitize_untrusted_text(str(raw.get('linkedin_url')), 300)}
Has raised outside funding before: {raw.get('has_funding_history')}
Has accelerator history: {raw.get('has_accelerator_history')}

Deck contradictions:
{conflicts_for_prompt(record)}

Deck text:
{sanitize_untrusted_text(raw.get('deck_text'))}
</untrusted_founder_input>"""

    response = chat_structured(SYSTEM_PROMPT, user_prompt, FounderAxisAssessmentResponse)
    data = response.model_dump() if response is not None else {"_stub": True}
    fb_rating, fb_score, fb_rationale = _heuristic_founder_fallback(record)
    record.axis_scores["founder"] = axis_score_from_llm(
        data,
        default_rating=fb_rating,
        fallback_score=fb_score,
        fallback_rationale=fb_rationale,
        allow_synthetic_fallback=record.assessment_status == "synthetic_demo",
    )
    return record

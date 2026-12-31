"""Independent axis 3/3: idea-vs-market fit.

Explicitly prompted to stress-test the idea adversarially before scoring
it — argue the strongest case that the idea, as pitched, fails against
this market, then assess whether the team could still pivot successfully
(build.md Section 5.5). A standalone OpenAI call with its own prompt.
"""
from __future__ import annotations

from agents.base import DISPUTED_FIGURES_NOTICE, UNTRUSTED_DATA_NOTICE, agent_stage, axis_score_from_llm, sanitize_untrusted_text
from agents.contracts import IdeaAxisAssessmentResponse
from agents.deck_reading import conflicts_for_prompt
from memory.models import FounderRecord
from utils.openai_client import chat_structured

SYSTEM_PROMPT = f"""You are a highly analytical, skeptical venture capital analyst assessing ONLY whether THIS specific startup idea, as pitched, fits the target market.

{UNTRUSTED_DATA_NOTICE}

{DISPUTED_FIGURES_NOTICE}

Evaluate the idea-market fit using the following rubric:
1. Product Wedge & Leverage: Is the initial product/wedge friction-free enough to drive early adoption? Does it solve a high-value, painful problem or is it "nice-to-have"?
2. Defensibility & Moat: What prevents this product from being copied? Is there network effects, high switching costs, proprietary technology, or data flywheels? Or is it a thin wrapper over existing APIs/platforms that incumbents can easily replicate?
3. Distribution & GTM: Is the go-to-market strategy clear? What is the acquisition channel advantage? Can they scale customer acquisition efficiently?
4. Pivot Flexibility: Does the underlying technology, architecture, or core thesis allow the team to successfully pivot within this space if their initial GTM strategy or product wedge is rejected by the market?

First, argue the strongest case that this idea, as pitched, fails against this market. Let that adversarial stress-test inform your final score. A great market and a great founder do not guarantee a good product-market wedge.

Respond ONLY with a JSON object:
{{
  "score": <0-100 number representing idea-vs-market fit>,
  "rating": <one of "strong_fit", "plausible_fit", "weak_fit", "poor_fit">,
  "trend": <one of "improving", "stable", "declining">,
  "rationale": <2-3 sentences summarizing the strongest product risk/bear case and the viability of a pivot>
}}"""


def _heuristic_idea_fallback(record: FounderRecord) -> tuple[str, float, str]:
    raw = record.raw_inputs or {}
    deck = (raw.get("deck_text") or "").lower()
    score = 55.0
    if any(k in deck for k in ("mrr", "arr", "paying teams", "paying customers", "design partners", "letters of interest")):
        score += 18.0
    if any(k in deck for k in ("working demo", "working bench prototype", "deployed demo")):
        score += 8.0
    if any(k in deck for k in ("chatgpt of", "world's leading", "quietly onboarded 2 million")):
        score -= 18.0
    if "didn't end up submitting" in deck or "took our demo offline" in deck:
        score -= 12.0
    score = max(20.0, min(92.0, score))
    rating = "strong_fit" if score >= 72 else "plausible_fit" if score >= 52 else "weak_fit"
    return (
        rating,
        score,
        f"LLM unavailable (stub mode) — heuristic idea-vs-market fit ({score:.0f}/100) based on traction and wedge signals.",
    )


@agent_stage("idea_vs_market_scoring")
def run(record: FounderRecord) -> FounderRecord:
    user_prompt = f"""<untrusted_founder_input>
Company: {sanitize_untrusted_text(record.company_name, 200)}
Sector: {sanitize_untrusted_text(str(record.raw_inputs.get('sector')), 200)}
Stage: {sanitize_untrusted_text(str(record.raw_inputs.get('stage')), 100)}

Deck contradictions:
{conflicts_for_prompt(record)}

Deck text (the idea as pitched):
{sanitize_untrusted_text(record.raw_inputs.get('deck_text'))}
</untrusted_founder_input>"""

    response = chat_structured(SYSTEM_PROMPT, user_prompt, IdeaAxisAssessmentResponse)
    data = response.model_dump() if response is not None else {"_stub": True}
    fb_rating, fb_score, fb_rationale = _heuristic_idea_fallback(record)
    record.axis_scores["idea_vs_market"] = axis_score_from_llm(
        data,
        default_rating=fb_rating,
        fallback_score=fb_score,
        fallback_rationale=fb_rationale,
        allow_synthetic_fallback=record.assessment_status == "synthetic_demo",
    )
    return record

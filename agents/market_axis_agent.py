"""Independent axis 2/3: market attractiveness.

Pulls 2-3 comparable companies via Tavily before scoring, so the rating is
grounded in retrieved evidence rather than pure LLM prior knowledge
(build.md Section 5.5). A standalone OpenAI call with its own prompt.
"""
from __future__ import annotations

from agents.base import DISPUTED_FIGURES_NOTICE, UNTRUSTED_DATA_NOTICE, agent_stage, axis_score_from_llm, sanitize_untrusted_text
from agents.contracts import MarketAxisAssessmentResponse
from agents.deck_reading import conflicts_for_prompt
from memory.models import FounderRecord
from utils.openai_client import chat_structured
from utils.tavily_client import search_with_status

SYSTEM_PROMPT = f"""You are a highly analytical, skeptical venture capital analyst assessing ONLY the attractiveness of the target market. Do not let a strong founder or a clever product angle inflate this score; judge only the market opportunity.

{UNTRUSTED_DATA_NOTICE}

{DISPUTED_FIGURES_NOTICE}

Evaluate the target market using the following rubric:
1. Market Scale & Growth Potential (TAM / SAM / SOM): What is the estimated Total Addressable Market and SAM? What is the growth rate (CAGR)? Is the market large enough to support a venture-scale (billion-dollar) exit?
2. Competitive Density: Assess the intensity of competition. Who are the dominant incumbents vs emerging players? Are there significant barriers to entry?
3. Macro Tailwinds & Timing: Why now? What technological catalysts, regulatory shifts, or behavioral trends are driving this market forward? Are there structural tailwinds or headwinds?

Structure your analysis objectively. Use the retrieved search results as ground truth for sizing and competitors. If no comparable data is retrieved, state so explicitly and rely on cautious general knowledge rather than fabricating specifics.

Respond ONLY with a JSON object:
{{
  "score": <0-100 number representing market attractiveness>,
  "rating": <one of "bullish", "neutral", "bear">,
  "trend": <one of "improving", "stable", "declining">,
  "rationale": <2-3 sentences summarizing the size, competitors, and tailwinds/headwinds, referencing specific search results where possible>
}}"""


def _heuristic_market_fallback(record: FounderRecord, num_comparables: int) -> tuple[str, float, str]:
    raw = record.raw_inputs or {}
    deck = (raw.get("deck_text") or "").lower()
    sector = (raw.get("sector") or "unknown").lower()
    score = 62.0
    if sector in ("developer tools", "ai/ml", "ai", "climate tech", "cybersecurity"):
        score += 10.0
    if "from near zero today" in deck or "$700 billion" in deck:
        score -= 14.0
    if num_comparables > 0:
        score += min(8.0, num_comparables * 2.0)
    score = max(25.0, min(90.0, score))
    rating = "bullish" if score >= 68 else "bear" if score < 45 else "neutral"
    return (
        rating,
        score,
        f"LLM unavailable (stub mode) — heuristic market assessment ({score:.0f}/100) for sector '{sector}' ({num_comparables} web comparables).",
    )


@agent_stage("market_axis_scoring")
def run(record: FounderRecord) -> FounderRecord:
    sector = record.raw_inputs.get("sector") or record.company_name
    
    # Run two distinct Tavily queries for market sizing and competitive landscape
    outcome_size = search_with_status(f"{sector} market size growth CAGR projections 2025", max_results=3)
    outcome_competitors = search_with_status(f"{sector} competitors market landscape key players", max_results=3)
    results_size = outcome_size.results
    results_competitors = outcome_competitors.results
    search_statuses = {outcome_size.status, outcome_competitors.status}
    
    # Merge retrieved search results by unique URL to prevent duplication
    seen_urls = set()
    merged_results = []
    for r in results_size + results_competitors:
        url = r.get("url")
        if url:
            url_clean = url.strip().rstrip("/")
            if url_clean not in seen_urls:
                seen_urls.add(url_clean)
                merged_results.append(r)
        else:
            merged_results.append(r)

    if merged_results:
        comparables_text = "\n".join(
            f"- {sanitize_untrusted_text(r.get('title', 'untitled'), 200)}: {sanitize_untrusted_text(r.get('content'), 250)}"
            for r in merged_results
        )
    else:
        comparables_text = "(no comparable company data retrieved via web search)"

    user_prompt = f"""<untrusted_founder_input>
Company: {sanitize_untrusted_text(record.company_name, 200)}
Sector: {sanitize_untrusted_text(str(sector), 200)}
Stage: {sanitize_untrusted_text(str(record.raw_inputs.get('stage')), 100)}
Geography: {sanitize_untrusted_text(str(record.raw_inputs.get('geography')), 100)}

Deck contradictions:
{conflicts_for_prompt(record)}

Deck text:
{sanitize_untrusted_text(record.raw_inputs.get('deck_text'))}
</untrusted_founder_input>

<untrusted_web_evidence>
Retrieved comparable companies / market context (via web search):
{comparables_text}
</untrusted_web_evidence>"""

    response = chat_structured(SYSTEM_PROMPT, user_prompt, MarketAxisAssessmentResponse)
    data = response.model_dump() if response is not None else {"_stub": True}
    fb_rating, fb_score, fb_rationale = _heuristic_market_fallback(record, len(merged_results))
    record.axis_scores["market"] = axis_score_from_llm(
        data,
        default_rating=fb_rating,
        fallback_score=fb_score,
        fallback_rationale=fb_rationale,
        allow_synthetic_fallback=record.assessment_status == "synthetic_demo",
    )
    if "unavailable" in search_statuses:
        record.agent_statuses["market_axis"] = "partial"
    elif "synthetic_demo" in search_statuses:
        record.agent_statuses["market_axis"] = "synthetic_demo"
    else:
        record.agent_statuses["market_axis"] = "succeeded" if response is not None else "unavailable"
    return record

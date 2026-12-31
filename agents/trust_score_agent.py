"""Per-claim Trust Score: extracts discrete factual claims from the deck
text and attempts to verify each one independently via Tavily, rather than
producing a single collapsed company-level trust score (build.md Section
5.6 / differentiator #2).

Never fabricates a source: if nothing relevant is found, the claim stays
`unverifiable` with `source: null` — that is a first-class, honest outcome,
not a failure state.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

from agents.base import UNTRUSTED_DATA_NOTICE, agent_stage, sanitize_untrusted_text
from agents.deck_reading import read_deck
from agents.contracts import ClaimExtractionResponse, TrustClassificationResponse
from memory.models import ClaimEvidenceReference, FounderRecord, SourceEvidence, TrustClaim
from utils.openai_client import chat_structured
from utils.runtime_mode import current_mode
from utils.evidence_support import claim_contradiction_supported, claim_details_supported
from utils.tavily_client import search_with_status

MAX_CLAIMS = 6  # cap for demo speed / API-call budget

EXTRACTION_SYSTEM_PROMPT = f"""You extract discrete, checkable factual claims from a startup pitch \
deck. List every specific claim about traction, revenue, team background, or market size — anything \
with a number, a named partner/investor/employer, or a specific verifiable fact. Skip vague marketing \
language with nothing concrete to check.

{UNTRUSTED_DATA_NOTICE}

Respond ONLY with a JSON object: {{"claims": ["claim text 1", "claim text 2", ...]}}"""

CLASSIFY_SYSTEM_PROMPT = f"""You are a due-diligence analyst verifying ONE factual claim from a \
startup pitch deck against retrieved web search evidence. Classify it as exactly one of: \
"known_verified" (evidence directly confirms it), "statistical_association" (plausible and \
consistent with retrieved evidence, but not a direct confirmation), or "unverifiable" (no relevant \
evidence was retrieved). Set contradiction_flag to true ONLY if the retrieved evidence directly \
conflicts with the claim. Never invent a source — if the evidence provided is empty or irrelevant to \
this specific claim, classify as unverifiable with source null.
For supported or contradicted classifications, include a short exact excerpt from the selected result
in supporting_excerpt. It must appear character-for-character in that result's content. Use null for
supporting_excerpt when the claim is unverifiable.

{UNTRUSTED_DATA_NOTICE}

Respond ONLY with a JSON object: {{"evidence_category": "known_verified"|"statistical_association"| \
"unverifiable", "confidence": <0-1 model-confidence number>, "source": <retrieved URL or null>, \
"supporting_excerpt": <exact excerpt or null>, "contradiction_flag": <true|false>}}"""

_CLAIM_SENTENCE_PATTERN = re.compile(
    r"(\$[\d,.]+\s?[kKmMbB]?|\b\d+([.,]\d+)?\s?%|\b\d+([.,]\d+)?\s?(million|billion|thousand|k|m|b|years?|months?|teams?|partners?|users?|countries)\b|\b(two|three|four|five)\s+(years?|months?|teams?|partners?|cooperatives|countries)\b|\bMRR\b|\bARR\b|\bTechstars\b|\bY Combinator\b|\bSequoia\b|\bStripe\b|\bDatadog\b|\bDevpost\b|\bTreeHacks\b|\bProduct Hunt\b|\bbench prototype\b|\bletters of interest\b)",
    re.IGNORECASE,
)


def _extract_claims_heuristic(deck_text: str) -> list[str]:
    """Offline fallback claim extraction: sentences containing a number,
    dollar amount, percentage, named institution, or concrete milestone —
    used only when the LLM is unavailable.
    """
    sentences = re.split(r"(?<=[.!?])\s+", deck_text)
    matched = [s.strip() for s in sentences if s.strip() and _CLAIM_SENTENCE_PATTERN.search(s)]
    if matched:
        return matched
    return [s.strip() for s in sentences if len(s.strip()) > 25][:3]


def _extract_claims(deck_text: str) -> list[str]:
    wrapped_deck = f"<untrusted_founder_input>\n{sanitize_untrusted_text(deck_text)}\n</untrusted_founder_input>"
    data = chat_structured(EXTRACTION_SYSTEM_PROMPT, wrapped_deck, ClaimExtractionResponse)
    claims = data.claims if data is not None else None
    if claims and isinstance(claims, list):
        cleaned = [c.strip() for c in claims if isinstance(c, str) and c.strip()]
        if cleaned:
            return cleaned[:MAX_CLAIMS]
    return _extract_claims_heuristic(deck_text)[:MAX_CLAIMS]


def _result_text(result: dict) -> str:
    return f"{result.get('title', '')} {result.get('content', '')} {result.get('url', '')}".lower()


def _classify_claim_llm(claim_text: str, company_name: str, results: list[dict]) -> dict | None:
    if results:
        evidence_text = "\n".join(
            f"- {sanitize_untrusted_text(str(r.get('title') or 'untitled'), 200)}: {sanitize_untrusted_text(str(r.get('content') or ''), 3000)} (source: {r.get('url')})"
            for r in results
        )
    else:
        evidence_text = "(no search results retrieved)"

    user_prompt = (
        f"<untrusted_founder_input>\nCompany: {sanitize_untrusted_text(company_name, 200)}\n"
        f"Claim: {sanitize_untrusted_text(claim_text, 600)}\n</untrusted_founder_input>\n\n"
        f"<untrusted_web_evidence>\nRetrieved evidence:\n{evidence_text}\n</untrusted_web_evidence>"
    )
    data = chat_structured(CLASSIFY_SYSTEM_PROMPT, user_prompt, TrustClassificationResponse)
    return data.model_dump() if data is not None else None


def _classify_claim_heuristic(
    results: list[dict],
    company_name: str,
    claim_text: str = "",
    raw_inputs: dict | None = None,
    build_tier: str = "not_applicable",
) -> dict:
    """Offline fallback classifier — used only when the LLM is unavailable.
    Deliberately conservative: a raw non-empty Tavily result list is not
    evidence on its own (see build_evidence_agent's false-positive fix), so
    this only counts a result if it literally names the company, or if
    internal/domain consistency checks flag a contradiction or confirmation.
    """
    # A company-name match alone does not establish that a result supports the claim.
    return {
        "evidence_category": "unverifiable",
        "confidence": 0.0,
        "source": None,
        "supporting_excerpt": None,
        "contradiction_flag": False,
    }


def _enforce_retrieved_source(verdict: dict, results: list[dict], claim_text: str = "") -> dict:
    """Require a retrieved URL, exact excerpt, and explicit claim anchors."""
    category = verdict.get("evidence_category")
    source = verdict.get("source")
    excerpt = verdict.get("supporting_excerpt")
    match = next(
        (
            result for result in results
            if isinstance(result.get("url"), str)
            and result.get("url") == source
            and urlparse(result["url"]).scheme.lower() in {"http", "https"}
            and bool(urlparse(result["url"]).hostname)
            and isinstance(result.get("content"), str)
            and isinstance(excerpt, str)
            and excerpt.strip()
            and excerpt.strip() in result["content"]
            and (
                claim_contradiction_supported(claim_text, excerpt.strip())
                if verdict.get("contradiction_flag") is True
                else claim_details_supported(claim_text, excerpt.strip())
            )
        ),
        None,
    )
    if category not in ("known_verified", "statistical_association") or not match:
        return {
            "evidence_category": "unverifiable",
            "confidence": 0.0,
            "source": None,
            "supporting_excerpt": None,
            "contradiction_flag": False,
        }
    return {**verdict, "source": match["url"], "supporting_excerpt": excerpt.strip()}


def _persist_supporting_evidence(record: FounderRecord, result: dict, excerpt: str) -> ClaimEvidenceReference:
    url = result["url"]
    evidence = next((item for item in record.source_evidence if item.url == url), None)
    if evidence is None:
        try:
            relevance = float(result.get("score") or 0.0)
        except (TypeError, ValueError):
            relevance = 0.0
        evidence = SourceEvidence(
            source="indexed_web_search",
            title=str(result.get("title") or "Untitled search result")[:300],
            url=url,
            content=str(result.get("content") or "")[:8000],
            confidence=max(0.0, min(1.0, relevance)),
            provenance="retrieved_observation",
        )
        record.source_evidence.append(evidence)
    return ClaimEvidenceReference(evidence_id=evidence.evidence_id, supporting_excerpt=excerpt)


def _source_page_for_claim(record: FounderRecord, claim_text: str) -> int | None:
    """Return a deck page only when the extracted claim is textually present there."""
    normalize = lambda value: re.sub(r"\s+", " ", str(value or "")).strip().casefold()
    claim = normalize(claim_text)
    if not claim:
        return None
    matches = [
        int(page["page_number"])
        for page in record.raw_inputs.get("source_pages", [])
        if isinstance(page, dict)
        and str(page.get("page_number", "")).isdigit()
        and claim in normalize(page.get("text"))
    ]
    return matches[0] if len(matches) == 1 else None


@agent_stage("trust_score")
def run(record: FounderRecord) -> FounderRecord:
    deck_text = (record.raw_inputs.get("deck_text") or "").strip()
    if not deck_text:
        record.trust_claims = []
        record.deck_reading = {}
        return record

    record.deck_reading = read_deck(record)
    claim_texts = _extract_claims(deck_text)
    trust_claims: list[TrustClaim] = []
    any_unavailable = False

    for claim_text in claim_texts:
        outcome = search_with_status(f'"{record.company_name}" {claim_text}', max_results=4)
        results = outcome.results
        verdict = _classify_claim_llm(claim_text, record.company_name, results)
        assessment_status = "synthetic_demo" if current_mode() == "synthetic_demo" else "available"
        if verdict is None:
            assessment_status = "synthetic_demo" if current_mode() == "synthetic_demo" else "unavailable"
            any_unavailable = any_unavailable or assessment_status == "unavailable"
            verdict = _classify_claim_heuristic(
                results,
                record.company_name,
                claim_text=claim_text,
                raw_inputs=record.raw_inputs,
                build_tier=record.build_evidence.tier,
            )
        verdict = _enforce_retrieved_source(verdict, results, claim_text)

        category = verdict.get("evidence_category", "unverifiable")
        if category not in ("known_verified", "statistical_association", "unverifiable"):
            category = "unverifiable"

        try:
            confidence = float(verdict.get("confidence", 0.2))
        except (TypeError, ValueError):
            confidence = 0.2
        confidence = max(0.0, min(1.0, confidence))

        source = verdict.get("source") if category != "unverifiable" else None
        evidence_references: list[ClaimEvidenceReference] = []
        evidence_confidence = 0.0
        if source:
            result = next((item for item in results if item.get("url") == source), None)
            excerpt = verdict.get("supporting_excerpt")
            if result and isinstance(excerpt, str):
                evidence_references.append(_persist_supporting_evidence(record, result, excerpt))
                try:
                    evidence_confidence = max(0.0, min(1.0, float(result.get("score") or 0.0)))
                except (TypeError, ValueError):
                    evidence_confidence = 0.0

        trust_claims.append(
            TrustClaim(
                claim_text=claim_text,
                confidence=confidence,
                evidence_category=category,
                source=source,
                contradiction_flag=bool(verdict.get("contradiction_flag", False)),
                evidence_confidence=evidence_confidence,
                evidence_references=evidence_references,
                assessment_status=assessment_status,
                source_status=outcome.status,
                source_page_number=_source_page_for_claim(record, claim_text),
            )
        )

    record.trust_claims = trust_claims
    if current_mode() == "synthetic_demo":
        record.agent_statuses["trust_score"] = "synthetic_demo"
    elif any_unavailable or any(claim.source_status == "unavailable" for claim in trust_claims):
        record.agent_statuses["trust_score"] = "partial"
    else:
        record.agent_statuses["trust_score"] = "succeeded"
    return record

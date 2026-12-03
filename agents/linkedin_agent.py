"""Collects public, indexed LinkedIn evidence for an activated founder."""
from __future__ import annotations

from urllib.parse import urlparse

from agents.base import agent_stage
from memory.models import FounderRecord, SourceEvidence
from utils.tavily_client import search_with_status


def _is_linkedin(url: str) -> bool:
    try:
        parsed = urlparse(url.strip())
        host = (parsed.hostname or "").lower()
        return (
            parsed.scheme.lower() in {"http", "https"}
            and (host == "linkedin.com" or host.endswith(".linkedin.com"))
            and parsed.username is None
            and parsed.password is None
        )
    except ValueError:
        return False


@agent_stage("linkedin_evidence")
def run(record: FounderRecord) -> FounderRecord:
    supplied_url = (record.raw_inputs.get("linkedin_url") or "").strip()
    query = f'site:linkedin.com/in "{record.name}"'
    if record.company_name:
        query += f' "{record.company_name}"'
    outcome = search_with_status(query, max_results=5)
    results = outcome.results
    evidence: list[SourceEvidence] = []
    seen: set[str] = set()
    for result in results:
        url = (result.get("url") or "").strip()
        if not url or not _is_linkedin(url) or url in seen:
            continue
        seen.add(url)
        provider_score = float(result.get("score") or 0.0)
        evidence.append(
            SourceEvidence(
                source="linkedin",
                title=result.get("title") or f"{record.name} on LinkedIn",
                url=url,
                content=(result.get("content") or "")[:4000],
                confidence=round(max(0.0, min(provider_score, 1.0)), 2),
                provenance="retrieved_observation",
            )
        )
    if supplied_url and _is_linkedin(supplied_url):
        evidence.append(
            SourceEvidence(
                source="linkedin",
                title=f"{record.name} — {record.company_name} (LinkedIn profile)",
                url=supplied_url,
                content=f"Founder supplied a LinkedIn profile URL for {record.name} ({record.company_name}); identity and employment are not independently confirmed.",
                confidence=0.0,
                provenance="founder_assertion",
            )
        )
    record.source_evidence = [
        item for item in record.source_evidence if item.source != "linkedin"
    ] + evidence
    if outcome.status == "unavailable":
        record.agent_statuses["linkedin_evidence"] = "partial"
    elif outcome.status == "synthetic_demo":
        record.agent_statuses["linkedin_evidence"] = "synthetic_demo"
    else:
        record.agent_statuses["linkedin_evidence"] = "succeeded"
    return record

"""Thin wrapper around the Tavily search API used for evidence retrieval.

If TAVILY_API_KEY is missing (or a call fails), returns an empty result
list rather than raising — every downstream agent already treats "no
evidence found" as a first-class, honest outcome (unverifiable).
"""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from utils.runtime_mode import current_mode
from utils.provider_usage import ProviderBudgetExceeded, current_usage
from utils.safe_urls import safe_public_http_url

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

logger = logging.getLogger(__name__)

_api_key = os.environ.get("TAVILY_API_KEY")
_client = None
if _api_key:
    try:
        from tavily import TavilyClient

        _client = TavilyClient(api_key=_api_key)
    except ImportError:
        logger.warning("tavily-python not installed; Tavily search disabled")


def is_live() -> bool:
    return _client is not None


@dataclass(frozen=True)
class SearchOutcome:
    results: list[dict]
    status: str
    provider: str = "tavily"


def _normalize_results(payload: object, max_results: int) -> list[dict] | None:
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        return None
    normalized = []
    for result in payload["results"][:max_results]:
        if not isinstance(result, dict):
            continue
        url = safe_public_http_url(result.get("url"))
        if not url:
            continue
        try:
            score = float(result.get("score") or 0.0)
        except (TypeError, ValueError):
            score = 0.0
        if not (score == score and abs(score) != float("inf")):
            score = 0.0
        normalized.append({
            "title": str(result.get("title") or "Untitled public result")[:500],
            "url": url,
            "content": str(result.get("content") or "")[:4000],
            "score": max(0.0, min(score, 1.0)),
        })
    return normalized


def search_with_status(query: str, *, max_results: int = 5) -> SearchOutcome:
    """Run indexed web search while preserving outage vs empty-result status."""
    query = (query or "").strip()[:1000]
    max_results = max(1, min(int(max_results), 10))
    if not query:
        return SearchOutcome([], "unavailable")
    if current_mode() == "synthetic_demo":
        return SearchOutcome([], "synthetic_demo")
    if _client is None:
        return SearchOutcome([], "unavailable")
    started = time.monotonic()
    try:
        usage = current_usage()
        if usage:
            usage.reserve_search()
        response = _client.search(query=query, max_results=max_results)
        if usage:
            usage.record_search_latency(time.monotonic() - started)
        results = _normalize_results(response, max_results)
        if results is None:
            if usage:
                usage.uncertain_outcome = True
            return SearchOutcome([], "unavailable")
        return SearchOutcome(results, "available" if results else "empty")
    except Exception as exc:  # noqa: BLE001
        usage = current_usage()
        if usage and not isinstance(exc, ProviderBudgetExceeded):
            usage.uncertain_outcome = True
            usage.record_search_latency(time.monotonic() - started)
        logger.warning("Tavily search failed (%s)", exc.__class__.__name__)
        return SearchOutcome([], "unavailable")


def search(query: str, *, max_results: int = 5) -> list[dict]:
    """Compatibility wrapper returning results only.

    New evidence-sensitive code should use ``search_with_status`` so a
    provider outage is not described as a successful empty search.
    """
    return search_with_status(query, max_results=max_results).results

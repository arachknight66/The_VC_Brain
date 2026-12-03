"""Collect public build artifacts without claiming automated functional review.

Founder-supplied URLs are stored as assertions and are never fetched here.
Public search matches are observations, not proof that software works. Only a
recorded human review may promote a finding to ``human_verified``.
"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

from agents.base import agent_stage
from memory.models import BuildEvidence, BuildEvidenceLogEntry, FounderRecord
from utils.tavily_client import SearchOutcome, search_with_status


def _has_build_claim(raw: dict) -> bool:
    return bool(raw.get("claimed_hackathon") or raw.get("claimed_demo_url"))


def _github_signal_is_thin(raw: dict) -> bool:
    return not raw.get("github_handle")


def _safe_public_result_url(url: str) -> bool:
    try:
        parsed = urlparse(url.strip())
        return (
            parsed.scheme.lower() in {"http", "https"}
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
        )
    except ValueError:
        return False


def _is_safe_public_url(url: str) -> tuple[bool, str]:
    """Validate a URL without requesting it; retained for explicit SSRF checks."""
    try:
        parsed = urlparse((url or "").strip())
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            return False, "Only absolute HTTP(S) URLs are accepted"
        if parsed.username is not None or parsed.password is not None:
            return False, "URLs containing credentials are blocked"
        host = parsed.hostname.lower()
        if host in {"localhost", "localhost.localdomain"} or host.endswith((".local", ".internal")):
            return False, "Local and internal hostnames are blocked"
        try:
            ip_address = ipaddress.ip_address(host)
            return (True, "") if ip_address.is_global else (False, "Non-public IP addresses are blocked")
        except ValueError:
            pass
        resolved = socket.getaddrinfo(
            host,
            parsed.port or (443 if parsed.scheme.lower() == "https" else 80),
            proto=socket.IPPROTO_TCP,
        )
        if not resolved:
            return False, "Hostname did not resolve"
        for item in resolved:
            if not ipaddress.ip_address(item[4][0]).is_global:
                return False, "Hostname resolved to a non-public address"
        return True, ""
    except socket.gaierror as exc:
        if getattr(exc, "errno", None) == socket.EAI_AGAIN:
            return True, "DNS check temporarily unavailable; URL is never fetched by this agent"
        return False, "Hostname did not resolve"
    except (ValueError, OSError):
        return False, "Malformed or unsafe URL"


def _result_text(result: dict) -> str:
    return f"{result.get('title', '')} {result.get('content', '')} {result.get('url', '')}".casefold()


def _find_corroborating_result(results: list[dict], needles: list[str]) -> dict | None:
    lowered_needles = [needle.casefold() for needle in needles if needle and len(needle) >= 3]
    for result in results:
        url = result.get("url")
        if not isinstance(url, str) or not _safe_public_result_url(url):
            continue
        if any(needle in _result_text(result) for needle in lowered_needles):
            return result
    return None


def _search_artifact(query: str, max_results: int, signal: str, needles: list[str]) -> BuildEvidenceLogEntry:
    outcome: SearchOutcome = search_with_status(query, max_results=max_results)
    if outcome.status == "synthetic_demo":
        return BuildEvidenceLogEntry(
            signal=signal,
            found=False,
            detail="Synthetic demo mode; live sources were not queried.",
            observation_status="synthetic_demo",
        )
    if outcome.status == "unavailable":
        return BuildEvidenceLogEntry(
            signal=signal,
            found=False,
            detail="Search provider unavailable; this check did not complete.",
            observation_status="unavailable",
        )
    match = _find_corroborating_result(outcome.results, needles)
    if match:
        title = str(match.get("title") or "Untitled public result")[:240]
        content = str(match.get("content") or "")[:300]
        return BuildEvidenceLogEntry(
            signal=signal,
            found=True,
            detail=f"Indexed web result observed: {title}. {content}".strip(),
            source_url=match["url"],
            observation_status="observed",
        )
    detail = "Search completed; no result naming the founder or company was observed."
    if outcome.results:
        detail += f" {len(outcome.results)} results were returned but did not match by name."
    return BuildEvidenceLogEntry(
        signal=signal,
        found=False,
        detail=detail,
        observation_status="not_observed",
    )


def _check_hackathon_platform(founder_name: str, company_name: str, claimed_hackathon: str | None) -> BuildEvidenceLogEntry:
    hackathon_clause = f' OR "{claimed_hackathon}" submission' if claimed_hackathon else ""
    query = f'"{founder_name}" OR "{company_name}" site:devpost.com OR site:dorahacks.io{hackathon_clause}'
    return _search_artifact(query, 5, "hackathon_platform", [company_name, founder_name])


def _check_claimed_demo_url(claimed_demo_url: str) -> BuildEvidenceLogEntry:
    """Record the founder's URL claim without making a server-side request."""
    try:
        parsed = urlparse(claimed_demo_url.strip())
        valid = (
            parsed.scheme.lower() in {"http", "https"}
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
        )
    except ValueError:
        valid = False
    if not valid:
        return BuildEvidenceLogEntry(
            signal="claimed_demo_url",
            found=False,
            detail="The supplied URL is malformed or uses an unsupported scheme.",
            observation_status="blocked",
        )
    return BuildEvidenceLogEntry(
        signal="claimed_demo_url",
        found=False,
        detail="Founder supplied this URL. VC Brain did not fetch or functionally verify it; request a human product review.",
        source_url=claimed_demo_url,
        observation_status="founder_assertion",
    )


def _check_demo_video(founder_name: str, company_name: str) -> BuildEvidenceLogEntry:
    query = f'"{founder_name}" "{company_name}" demo OR walkthrough site:youtube.com OR site:loom.com'
    return _search_artifact(query, 5, "demo_video", [company_name, founder_name])


def _check_product_hunt(company_name: str) -> BuildEvidenceLogEntry:
    query = f'"{company_name}" site:producthunt.com'
    return _search_artifact(query, 3, "product_hunt", [company_name])


@agent_stage("build_evidence")
def run(record: FounderRecord) -> FounderRecord:
    raw = record.raw_inputs
    if not (_has_build_claim(raw) and _github_signal_is_thin(raw)):
        record.build_evidence = BuildEvidence(tier="not_applicable")
        record.agent_statuses["build_evidence"] = "not_applicable"
        return record

    evidence_log: list[BuildEvidenceLogEntry] = [
        _check_hackathon_platform(record.name, record.company_name, raw.get("claimed_hackathon")),
    ]
    if raw.get("claimed_demo_url"):
        evidence_log.append(_check_claimed_demo_url(str(raw["claimed_demo_url"])))
    evidence_log.extend([
        _check_demo_video(record.name, record.company_name),
        _check_product_hunt(record.company_name),
    ])

    observed_artifact = any(
        item.found and item.observation_status == "observed"
        for item in evidence_log
    )
    unavailable_sources = any(item.observation_status == "unavailable" for item in evidence_log)
    tier = "public_artifact_observed" if observed_artifact else "unverifiable"
    record.build_evidence = BuildEvidence(
        tier=tier,
        signals_checked=[item.signal for item in evidence_log],
        evidence_log=evidence_log,
    )
    if unavailable_sources:
        record.agent_statuses["build_evidence"] = "partial"
    elif all(item.observation_status == "not_observed" for item in evidence_log if item.signal != "claimed_demo_url"):
        record.agent_statuses["build_evidence"] = "succeeded"
    elif any(item.observation_status == "synthetic_demo" for item in evidence_log):
        record.agent_statuses["build_evidence"] = "synthetic_demo"
    else:
        record.agent_statuses["build_evidence"] = "succeeded"
    return record

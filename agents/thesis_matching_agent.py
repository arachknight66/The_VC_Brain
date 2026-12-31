"""Fast first-pass screening: does the founder record match the fund's thesis?

Uses keyword matching rather than an LLM call, deliberately — this stage
exists specifically to filter out clear non-fits *before* spending API
calls on full 3-axis scoring / trust verification (build.md Section 5.4).

Live evaluations call run_for_fund() with the thesis the fund saved. run() and
DEFAULT_THESIS serve the synthetic demo and other callers without a fund.
"""
from __future__ import annotations

import re

from agents.base import agent_stage
from memory.models import FounderRecord

DEFAULT_THESIS = {
    "sectors": [
        "fintech",
        "ai/ml",
        "ai",
        "developer tools",
        "climate tech",
        "healthtech",
        "productivity",
        "saas",
        "web3/crypto",
        "b2b enterprise",
        "deep tech",
        "edtech",
        "e-commerce",
        "logistics",
        "cybersecurity",
        "hardware",
        "space tech",
        "robotics",
        "proptech",
        "energy",
        "gaming",
    ],
    "stages": ["pre-seed", "seed"],
    "geographies": [
        "us",
        "eu",
        "global",
        "remote",
        "latam",
        "apac",
        "mena",
        "uk",
        "canada",
        "india",
        "southeast asia",
        "east asia",
        "africa",
    ],
    "check_size": "$250K-$1.5M",
    "ownership_target": "7-15%",
    "risk_appetite": "high",
}


def _matches(value: str | None, allowed: list[str]) -> bool:
    if not value:
        return True  # unknown field: don't screen out on missing data alone
    return value.strip().lower() in {a.lower() for a in allowed}


@agent_stage("thesis_matching")
def run(record: FounderRecord, thesis: dict | None = None) -> FounderRecord:
    thesis = thesis or DEFAULT_THESIS
    raw = record.raw_inputs

    sector_ok = _matches(raw.get("sector"), thesis["sectors"])
    stage_ok = _matches(raw.get("stage"), thesis["stages"])
    geo_ok = _matches(raw.get("geography"), thesis["geographies"])

    if sector_ok and stage_ok and geo_ok:
        record.screened_out = False
        record.screened_out_reason = None
        return record

    reasons = []
    if not sector_ok:
        reasons.append(f"sector '{raw.get('sector')}' outside thesis sectors {thesis['sectors']}")
    if not stage_ok:
        reasons.append(f"stage '{raw.get('stage')}' outside thesis stages {thesis['stages']}")
    if not geo_ok:
        reasons.append(f"geography '{raw.get('geography')}' outside thesis geographies {thesis['geographies']}")

    record.screened_out = True
    record.screened_out_reason = "; ".join(reasons)
    return record


# --- A fund's own thesis -------------------------------------------------------

_STAGE_PATTERNS = (
    ("pre-seed", r"pre[\s-]?seed"),
    ("seed", r"seed(?:\+|\s+plus|\s+extension)?"),
    ("series a", r"series[\s-]?a"),
    ("series b+", r"series[\s-]?(?:b\+?|[c-h])|growth|late[\s-]stage"),
)

# Only fields that say which market a company is in. AI and SaaS describe how a
# product is built or sold, so on their own they never put a company outside a thesis.
_SECTOR_PATTERNS = {
    "ai & infra": r"\b(?:ai|a\.i\.|ml|artificial intelligence|machine learning|llms?|infra(?:structure)?)\b",
    "developer tools": r"\b(?:dev(?:eloper)?[\s-]?tools?|devops)\b",
    "climate & energy": r"\b(?:climate(?:[\s-]?tech)?|energy|clean[\s-]?tech|carbon|solar|batter(?:y|ies))\b",
    "fintech": r"\b(?:fin[\s-]?tech|payments?|banking|insur[\s-]?tech|insurance|lending)\b",
    "enterprise saas": r"\b(?:saas|enterprise|b2b)\b",
    "bio & health": r"\b(?:bio(?:[\s-]?tech)?|health(?:[\s-]?(?:care|tech))?|med[\s-]?tech|pharma|therapeutics)\b",
}
_HORIZONTAL_SECTORS = {"ai & infra", "enterprise saas"}


def _stage_of(value: str) -> str | None:
    cleaned = value.strip().lower()
    return next((name for name, pattern in _STAGE_PATTERNS if re.fullmatch(pattern, cleaned)), None)


def _sectors_of(value: str) -> set[str]:
    return {name for name, pattern in _SECTOR_PATTERNS.items() if re.search(pattern, value.lower())}


def parse_fund_thesis(summary: str | None) -> dict[str, list[str]]:
    """Read the stages and sectors a fund ticked from its saved thesis text.

    The text looks like ``Stages: Seed, Series A · Sectors: FinTech · free text``.
    Only those lists screen companies. Free text is not interpreted: a rule that
    misreads "no crypto" would turn good companies away without anyone noticing.
    """
    thesis: dict[str, list[str]] = {"stages": [], "sectors": []}
    for part in (summary or "").split("·"):
        label, colon, values = part.partition(":")
        key = label.strip().lower()
        if not colon or key not in thesis:
            continue
        for value in values.split(","):
            name = value.strip().lower()
            known = _stage_of(name) if key == "stages" else (name if name in _SECTOR_PATTERNS else None)
            if known is None:
                # An entry nobody can match makes the whole list unsafe to screen on.
                thesis[key] = []
                break
            thesis[key].append(known)
    return thesis


@agent_stage("thesis_matching")
def run_for_fund(record: FounderRecord, thesis_summary: str | None) -> FounderRecord:
    """Screen a company against the fund's own thesis.

    A company is screened out only when its stage or sector is recognised and the
    fund's list leaves it out. Missing or unfamiliar values go on to evaluation.
    """
    thesis = parse_fund_thesis(thesis_summary)
    raw = record.raw_inputs
    reasons = []

    stage = _stage_of(str(raw.get("stage") or ""))
    if thesis["stages"] and stage and stage not in thesis["stages"]:
        reasons.append(f"Its stage ({raw['stage']}) is not one your fund invests in ({', '.join(thesis['stages'])}).")

    sectors = _sectors_of(str(raw.get("sector") or ""))
    if thesis["sectors"] and sectors - _HORIZONTAL_SECTORS and not sectors & set(thesis["sectors"]):
        reasons.append(f"Its sector ({raw['sector']}) is not one your fund focuses on ({', '.join(thesis['sectors'])}).")

    record.screened_out = bool(reasons)
    record.screened_out_reason = " ".join(reasons) or None
    return record

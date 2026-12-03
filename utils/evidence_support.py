"""Conservative lexical guardrails for claim-to-evidence support.

These checks only reject citations that omit explicit claim anchors. Passing
them is not proof of semantic entailment and must not replace human review or
the held-out evidence-quality benchmark.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

_NUMBER_FACT = re.compile(
    r"(?<![\w.])(?:(?P<iso>USD|EUR|GBP)\s*|(?P<symbol>[$€£])\s*)?"
    r"(?P<number>\d[\d,]*(?:\.\d+)?)"
    r"(?:\s*(?P<unit>%|percent|billion|million|thousand|years?|months?|weeks?|days?|users?|customers?|founders?|teams?|k|m|b|x))?"
    r"(?!\w)", re.IGNORECASE,
)
_PROPER_TOKEN = re.compile(r"\b[A-Z][A-Za-z0-9&.'’\-]*\b")
_ENTITY_STOPWORDS = {
    "a", "an", "and", "api", "arr", "as", "at", "b2b", "billion", "company",
    "co", "cagr", "customers", "days", "founder", "founders", "from", "for",
    "growth", "in", "inc", "k", "m", "market", "million", "ml", "mrr", "of",
    "on", "our", "percent", "profit", "revenue", "series", "startup", "team",
    "the", "to", "users", "was", "were", "with", "years", "yoy", "qoq", "ai",
    "usd", "eur", "gbp", "uk", "us",
}

# Terms that identify the dimension of a numerical assertion. Each family
# allows common wording variants while keeping different metrics distinct.
_METRIC_FAMILIES = (
    {"revenue", "arr", "annual recurring revenue"},
    {"mrr", "monthly recurring revenue"},
    {"funding", "raised", "raise", "investment", "financing", "fundraise"},
    {"valuation", "valued"},
    {"users", "user", "active users", "monthly active users", "mau", "dau"},
    {"customers", "customer", "clients"},
    {"growth", "grew", "increased", "increase", "growth rate"},
    {"profit", "profitable", "net income", "ebitda"},
    {"loss", "net loss"},
    {"burn", "burn rate"},
    {"runway"},
    {"churn"},
    {"market size", "tam", "total addressable market", "sam", "som"},
    {"contracts", "contract"},
    {"pilots", "pilot"},
    {"headcount", "employee", "employees", "staff", "personnel", "people"},
    {"production", "output", "capacity", "units produced", "units monthly"},
    {"concentration", "contributes", "revenue share", "share of revenue", "largest customer"},
)

_FORECAST_LANGUAGE = re.compile(
    r"\b(forecast(?:ed|s|ing)?|project(?:ed|s|ing)?|plan(?:ned|s|ning)?|target(?:ed|s)?|"
    r"pipeline|opportunity value|expected|budgeted)\b", re.IGNORECASE,
)
_ACTUAL_LANGUAGE = re.compile(
    r"\b(actuals?|recognized|realized|generated|reported|booked|produced|delivered)\b",
    re.IGNORECASE,
)
_UNPAID_LANGUAGE = re.compile(r"\b(unpaid|free|non[- ]paying|design[- ]partner|pilot)\b", re.IGNORECASE)
_DATE_PERIOD = re.compile(
    r"\b(?:FY\s*\d{4}|Q[1-4]\s*\d{4}|\d{4}\s+Q[1-4]|"
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+\d{1,2},?\s+\d{4}|\d{4}-\d{2}-\d{2})\b", re.IGNORECASE,
)


def _periods(text: str) -> set[str]:
    return {re.sub(r"\s+", "", value).casefold().replace(",", "") for value in _DATE_PERIOD.findall(text)}


def _temporal_dimension_compatible(claim_text: str, excerpt: str) -> bool:
    claim_forecast = bool(_FORECAST_LANGUAGE.search(claim_text))
    excerpt_forecast = bool(_FORECAST_LANGUAGE.search(excerpt))
    excerpt_actual = bool(_ACTUAL_LANGUAGE.search(excerpt)) and not excerpt_forecast
    if claim_forecast != excerpt_forecast:
        return False
    if bool(_ACTUAL_LANGUAGE.search(claim_text)) and not excerpt_actual:
        return False
    claim_periods = _periods(claim_text)
    excerpt_periods = _periods(excerpt)
    if claim_periods and not claim_periods.issubset(excerpt_periods):
        return False
    return True


def _evidence_segments(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"(?<=[.!?;])\s+|\n+", text) if part.strip()]


def _business_qualifiers_compatible(claim_text: str, excerpt: str) -> bool:
    claim = claim_text.casefold()
    source = excerpt.casefold()
    if "contracted" in claim or "signed contract" in claim:
        if not re.search(r"\b(contracted|signed|executed contract|contract schedule)\b", source):
            return False
    if "paying" in claim or "paid customer" in claim:
        if _UNPAID_LANGUAGE.search(source):
            return False
        if not re.search(r"\b(paid|paying|payment|revenue|invoice|subscription)\b", source):
            return False
    if "recognized revenue" in claim and not re.search(r"\b(recognized|recognition)\b", source):
        return False
    if "marketplace revenue" in claim and "marketplace revenue" not in source:
        return False
    if ("gross merchandise value" in claim or re.search(r"\bGMV\b", claim_text)):
        if not re.search(r"\b(gross merchandise value|GMV)\b", excerpt, re.IGNORECASE):
            return False
    if re.search(r"\b(current|actual)\s+(?:production|output)\b", claim):
        if re.search(r"\b(designed|design)\s+(?:capacity|output|for)\b", source):
            return False
        if not re.search(r"\b(current|actual|currently|output|produced)\b", source):
            return False
    return True


def _number_facts(text: str) -> set[tuple[str | None, Decimal, str | None]]:
    facts: set[tuple[str | None, Decimal, str | None]] = set()
    unit_scale = {
        "k": Decimal(1_000), "thousand": Decimal(1_000),
        "m": Decimal(1_000_000), "million": Decimal(1_000_000),
        "b": Decimal(1_000_000_000), "billion": Decimal(1_000_000_000),
    }
    currency_symbols = {"$": "USD", "€": "EUR", "£": "GBP"}
    for match in _NUMBER_FACT.finditer(text):
        try:
            value = Decimal(match.group("number").replace(",", ""))
        except InvalidOperation:
            continue
        raw_unit = (match.group("unit") or "").casefold()
        currency = (match.group("iso") or "").upper() or currency_symbols.get(match.group("symbol") or "")
        if raw_unit in {"%", "percent"}:
            value *= Decimal(1)
            unit = "%"
        elif raw_unit in unit_scale:
            value *= unit_scale[raw_unit]
            unit = "amount"
        elif raw_unit in {"year", "years", "month", "months", "week", "weeks", "day", "days",
                          "user", "users", "customer", "customers", "founder", "founders", "team", "teams", "x"}:
            unit = {"years": "year", "months": "month", "weeks": "week", "days": "day",
                    "users": "user", "customers": "customer", "founders": "founder", "teams": "team"}.get(raw_unit, raw_unit)
        else:
            unit = None
        facts.add((currency, value.normalize(), unit))
    return facts


def _named_anchors(text: str) -> set[str]:
    return {
        token.casefold().rstrip(".'’")
        for token in _PROPER_TOKEN.findall(text)
        if token.casefold().rstrip(".'’") not in _ENTITY_STOPWORDS
        and len(token.rstrip(".'’")) > 1
    }


def _metric_families(text: str) -> list[set[str]]:
    normalized = re.sub(r"\s+", " ", text.casefold())
    return [family for family in _METRIC_FAMILIES if any(
        re.search(rf"(?<!\w){re.escape(term)}(?!\w)", normalized)
        for term in family
    )]


def claim_details_supported(claim_text: str, excerpt: str) -> bool:
    """Reject an excerpt that omits explicit numeric, metric, or name anchors.

    A claim's currency must match when it is stated. A missing currency in the
    claim is allowed to match a source that adds one. Numeric units and values
    must otherwise match (so 10m and 10 million are equivalent). Metric-family
    mentions and capitalized name tokens in the claim must also appear in the
    excerpt. Claims with no extractable anchors retain the existing exact
    excerpt/provenance requirements.
    """
    if not isinstance(claim_text, str) or not isinstance(excerpt, str):
        return False
    claim_numbers = _number_facts(claim_text)
    segments = _evidence_segments(excerpt)
    for currency, value, unit in claim_numbers:
        matching_segments = [segment for segment in segments if any(
            (currency is None or currency == source_currency)
            and value == source_value and unit == source_unit
            for source_currency, source_value, source_unit in _number_facts(segment)
        )]
        if not any(
            _temporal_dimension_compatible(claim_text, segment)
            and _business_qualifiers_compatible(claim_text, segment)
            and all(any(re.search(rf"(?<!\w){re.escape(term)}(?!\w)", segment.casefold())
                        for term in family) for family in _metric_families(claim_text))
            for segment in matching_segments
        ):
            return False

    if not _named_anchors(claim_text).issubset(_named_anchors(excerpt)):
        return False

    normalized_excerpt = re.sub(r"\s+", " ", excerpt.casefold())
    for family in _metric_families(claim_text):
        if not any(re.search(rf"(?<!\w){re.escape(term)}(?!\w)", normalized_excerpt) for term in family):
            return False
    return True


def claim_contradiction_supported(claim_text: str, excerpt: str) -> bool:
    """Allow a contradiction only when entity, metric, and numeric dimension align.

    At least one comparable numeric value must differ. This catches direct
    disagreements such as $10m versus $5m ARR, while preventing an unrelated
    amount or a matching year from carrying a contradiction classification.
    It remains a lexical guardrail, not semantic verification.
    """
    if not isinstance(claim_text, str) or not isinstance(excerpt, str):
        return False
    if not _temporal_dimension_compatible(claim_text, excerpt):
        return False
    claim_entities = _named_anchors(claim_text)
    excerpt_entities = _named_anchors(excerpt)
    if not claim_entities or not claim_entities.issubset(excerpt_entities):
        return False

    claim_facts = _number_facts(claim_text)
    claim_families = _metric_families(claim_text)
    segments = _evidence_segments(excerpt)
    comparable_units = {"amount", "%", "x", "user", "customer", "founder", "team"}
    for claim_currency, claim_value, claim_unit in claim_facts:
        if claim_unit not in comparable_units:
            continue
        for segment in segments:
            if not _temporal_dimension_compatible(claim_text, segment):
                continue
            if not all(any(re.search(rf"(?<!\w){re.escape(term)}(?!\w)", segment.casefold())
                           for term in family) for family in claim_families):
                continue
            if "marketplace revenue" in claim_text.casefold() and "marketplace revenue" not in segment.casefold():
                continue
            if any(
                claim_unit == source_unit
                and (claim_currency is None or claim_currency == source_currency)
                and claim_value != source_value
                for source_currency, source_value, source_unit in _number_facts(segment)
            ):
                return True
    return False

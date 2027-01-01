"""Founder Score formula (build.md Section 5.9).

founder_score.value is a weighted blend of three components, each 0-100:
  - axis_component (60%): mean of the three independent axis scores
    (founder / market / idea_vs_market). NOTE: this is the one place the
    three axes are combined — axis_scores itself is never collapsed; this
    is a *separate*, persistent cross-opportunity metric, not "the"
    investment decision.
  - trust_component (25%): the mean of a Beta distribution over "this founder's
    checkable claims hold up", times 100. It starts at one pseudo-count each way,
    which is 50. A verified claim adds one for, an association adds half for,
    and a contradiction with cited evidence adds one against. A claim nobody
    could check adds nothing: finding no source is equally likely whether the
    claim is true or false, so it carries no information about which.
  - build_component (15%): a fixed score for the build_evidence tier. No build
    claim and an unverifiable one both sit at the neutral 50, and every tier of
    observed evidence sits above it, so more evidence never lowers the score.
    Automated observations do not imply software quality.

Search relevance does not enter the value: it says how well a page matched the
query, not how strongly it supports the claim.

founder_score.confidence is where missing evidence shows. It reflects how much
independent evidence backs the value (entity resolution confidence, the fraction
of trust claims that cleared "unverifiable", and the build-evidence tier), and is
capped at 0.5 when the score relies on the cold-start public-footprint fallback
(Section 5.10), since that's an explicitly lower-confidence proxy signal.

The pseudo-counts and tier scores are judgement, not calibrated on outcomes.
"""
from __future__ import annotations

import hashlib

from memory.models import FounderRecord, SourceEvidence, TrustClaim

AXIS_WEIGHT = 0.60
TRUST_WEIGHT = 0.25
BUILD_WEIGHT = 0.15
SCORING_FORMULA_VERSION = "evidence-grounded-v3"

NEUTRAL_SCORE = 50.0

BUILD_TIER_SCORE = {
    "human_verified": 100.0,
    "public_artifact_observed": 60.0,
    "endpoint_reachable": 55.0,
}

# How far each tier supports the score, not how good the product is.
BUILD_TIER_CONFIDENCE = {
    "human_verified": 1.0,
    "public_artifact_observed": 0.45,
    "endpoint_reachable": 0.3,
    "unverifiable": 0.2,
}

# Three runs of one unchanged deck scored 59, 61 and 63, so a smaller move between two
# decks cannot be told apart from the model's own variation.
TREND_EPSILON = 5.0


def deck_fingerprint(record: FounderRecord) -> str:
    """Identifies the deck text, whatever its spacing. Stored with each result."""
    text = " ".join(str(record.raw_inputs.get("deck_text") or "").split()).casefold()
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _axis_component(record: FounderRecord) -> float:
    scores = [a.score for a in record.axis_scores.values()]
    return sum(scores) / len(scores) if scores else 50.0


def _has_cited_evidence(claim: TrustClaim, evidence_by_id: dict[str, SourceEvidence]) -> bool:
    """True when a stored, retrieved source contains the excerpt the claim cites."""
    return any(
        (evidence := evidence_by_id.get(reference.evidence_id)) is not None
        and reference.supporting_excerpt.strip()
        and reference.supporting_excerpt.strip() in evidence.content
        and evidence.provenance in {"retrieved_observation", "human_review"}
        for reference in claim.evidence_references
    )


def _trust_component(record: FounderRecord) -> float:
    evidence_by_id = {evidence.evidence_id: evidence for evidence in record.source_evidence}
    supported = contradicted = 1.0
    for claim in record.trust_claims:
        if claim.evidence_category == "unverifiable" or not _has_cited_evidence(claim, evidence_by_id):
            continue
        if claim.contradiction_flag:
            contradicted += 1.0
        elif claim.evidence_category == "known_verified":
            supported += 1.0
        else:
            supported += 0.5
    return 100.0 * supported / (supported + contradicted)


def _build_component(record: FounderRecord) -> float:
    return BUILD_TIER_SCORE.get(record.build_evidence.tier, NEUTRAL_SCORE)


def compute_founder_score(record: FounderRecord, previous_value: float | None = None) -> None:
    """Computes and writes record.founder_score.value / trend / confidence
    in place. Does NOT touch confidence_basis or history — those are set by
    the cold-start agent and the store's upsert(), respectively.
    """
    axis_component = _axis_component(record)
    trust_component = _trust_component(record)
    build_component = _build_component(record)

    value = axis_component * AXIS_WEIGHT + trust_component * TRUST_WEIGHT + build_component * BUILD_WEIGHT
    value = max(0.0, min(100.0, value))

    if previous_value is None or abs(value - previous_value) <= TREND_EPSILON:
        trend = "stable"
    elif value > previous_value:
        trend = "improving"
    else:
        trend = "declining"

    evidence_signals = []
    if record.entity_resolution_confidence is not None:
        evidence_signals.append(record.entity_resolution_confidence)
    if record.trust_claims:
        evidence_by_id = {evidence.evidence_id: evidence for evidence in record.source_evidence}
        verified_fraction = sum(
            1 for claim in record.trust_claims
            if not claim.contradiction_flag
            and claim.evidence_category != "unverifiable"
            and _has_cited_evidence(claim, evidence_by_id)
        ) / len(record.trust_claims)
        evidence_signals.append(verified_fraction)
    if record.build_evidence.tier in BUILD_TIER_CONFIDENCE:
        evidence_signals.append(BUILD_TIER_CONFIDENCE[record.build_evidence.tier])
    confidence = sum(evidence_signals) / len(evidence_signals) if evidence_signals else 0.5

    if (
        record.founder_score.confidence_basis == "public_footprint_fallback"
        and record.build_evidence.tier != "human_verified"
    ):
        confidence = min(confidence, 0.5)

    record.founder_score.value = round(value, 1)
    record.founder_score.trend = trend
    record.founder_score.confidence = round(confidence, 2)

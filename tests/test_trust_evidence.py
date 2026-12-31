from __future__ import annotations

import pytest

from unittest.mock import patch

from agents import trust_score_agent
from memory.models import FounderRecord
from utils.tavily_client import SearchOutcome


def test_model_cannot_attach_a_source_not_returned_by_search():
    record = FounderRecord(
        name="Founder",
        company_name="Evidence Co",
        source_channel="inbound",
        raw_inputs={"deck_text": "Evidence Co has $10m ARR."},
    )
    results = [{"title": "Company result", "url": "https://source.example/company", "content": "Evidence Co"}]
    verdict = {
        "evidence_category": "known_verified",
        "confidence": 0.99,
        "source": "https://invented.example/proof",
        "supporting_excerpt": "Evidence Co",
        "contradiction_flag": False,
    }

    with (
        patch.object(trust_score_agent, "_extract_claims", return_value=["Evidence Co has $10m ARR."]),
        patch.object(trust_score_agent, "search_with_status", return_value=SearchOutcome(results, "available")),
        patch.object(trust_score_agent, "_classify_claim_llm", return_value=verdict),
    ):
        trust_score_agent.run(record)

    assert len(record.trust_claims) == 1
    assert record.trust_claims[0].evidence_category == "unverifiable"
    assert record.trust_claims[0].source is None
    assert not record.trust_claims[0].evidence_references


def test_claim_page_provenance_requires_exact_text_on_one_stored_page():
    record = FounderRecord(
        name="Founder", company_name="Evidence Co", source_channel="inbound",
        raw_inputs={"source_pages": [
            {"page_number": 2, "text": "Evidence Co has $10m ARR.\nMore details."},
            {"page_number": 3, "text": "Other claim."},
        ]},
    )
    assert trust_score_agent._source_page_for_claim(record, "Evidence Co has $10m ARR.") == 2
    assert trust_score_agent._source_page_for_claim(record, "Evidence Co generated $10m ARR.") is None
    record.raw_inputs["source_pages"].append({"page_number": 4, "text": "Evidence Co has $10m ARR."})
    assert trust_score_agent._source_page_for_claim(record, "Evidence Co has $10m ARR.") is None


def test_verified_claim_requires_and_persists_exact_supporting_excerpt():
    record = FounderRecord(
        name="Founder",
        company_name="Evidence Co",
        source_channel="inbound",
        raw_inputs={"deck_text": "Evidence Co has $10m ARR."},
    )
    results = [{
        "title": "Company result",
        "url": "https://source.example/company",
        "content": "Evidence Co reported annual recurring revenue of $10m in 2025.",
        "score": 0.92,
    }]
    verdict = {
        "evidence_category": "known_verified",
        "confidence": 0.91,
        "source": "https://source.example/company",
        "supporting_excerpt": "Evidence Co reported annual recurring revenue of $10m in 2025.",
        "contradiction_flag": False,
    }

    with (
        patch.object(trust_score_agent, "_extract_claims", return_value=["Evidence Co has $10m ARR."]),
        patch.object(trust_score_agent, "search_with_status", return_value=SearchOutcome(results, "available")),
        patch.object(trust_score_agent, "_classify_claim_llm", return_value=verdict),
    ):
        trust_score_agent.run(record)

    claim = record.trust_claims[0]
    assert claim.evidence_category == "known_verified"
    assert claim.evidence_confidence == 0.92
    assert len(claim.evidence_references) == 1
    reference = claim.evidence_references[0]
    evidence = record.source_evidence[0]
    assert reference.evidence_id == evidence.evidence_id
    assert reference.supporting_excerpt in evidence.content
    assert evidence.provenance == "retrieved_observation"


def test_model_cannot_cite_a_retrieved_url_with_an_invented_excerpt():
    results = [{
        "title": "Company result",
        "url": "https://source.example/company",
        "content": "Evidence Co recently hired a product lead.",
    }]
    verdict = {
        "evidence_category": "known_verified",
        "confidence": 0.99,
        "source": "https://source.example/company",
        "supporting_excerpt": "Evidence Co generated $10m ARR.",
        "contradiction_flag": False,
    }

    enforced = trust_score_agent._enforce_retrieved_source(verdict, results)

    assert enforced["evidence_category"] == "unverifiable"
    assert enforced["source"] is None


def test_same_entity_and_metric_numeric_conflict_can_reach_persistence():
    excerpt = "Evidence Co reported $5m in annual recurring revenue for 2025."
    verdict = {
        "evidence_category": "known_verified",
        "confidence": 0.91,
        "source": "https://source.example/company",
        "supporting_excerpt": excerpt,
        "contradiction_flag": True,
    }
    results = [{"url": "https://source.example/company", "content": excerpt}]

    enforced = trust_score_agent._enforce_retrieved_source(
        verdict, results, "Evidence Co had $10m ARR in 2025."
    )

    assert enforced["evidence_category"] == "known_verified"
    assert enforced["contradiction_flag"] is True
    assert enforced["supporting_excerpt"] == excerpt


def test_contradiction_without_same_metric_or_numeric_dimension_fails_closed():
    excerpt = "Evidence Co raised $5m in 2025."
    verdict = {
        "evidence_category": "known_verified",
        "confidence": 0.91,
        "source": "https://source.example/company",
        "supporting_excerpt": excerpt,
        "contradiction_flag": True,
    }
    results = [{"url": "https://source.example/company", "content": excerpt}]

    enforced = trust_score_agent._enforce_retrieved_source(
        verdict, results, "Evidence Co had $10m ARR in 2025."
    )

    assert enforced["evidence_category"] == "unverifiable"
    assert enforced["source"] is None

    from utils.evidence_support import claim_contradiction_supported
    assert not claim_contradiction_supported(
        "Evidence Co has $10 million ARR.",
        "Evidence Co raised $5 million in 2025. Evidence Co ARR was $10 million.",
    )


def test_forecast_cannot_support_or_contradict_an_actual_revenue_claim():
    from utils.evidence_support import claim_contradiction_supported, claim_details_supported

    claim = "Evidence Co FY2026 actual revenue was $7 million."
    forecast = "Evidence Co FY2026 plan forecasts $7 million revenue; FY2025 actuals were $2 million."
    assert claim_details_supported(claim, forecast) is False
    assert claim_contradiction_supported(claim, forecast) is False

    verdict = {
        "evidence_category": "known_verified", "confidence": 0.99,
        "source": "https://source.example/company", "supporting_excerpt": forecast,
        "contradiction_flag": False,
    }
    enforced = trust_score_agent._enforce_retrieved_source(
        verdict, [{"url": verdict["source"], "content": forecast}], claim,
    )
    assert enforced["evidence_category"] == "unverifiable"
    assert enforced["source"] is None

    assert claim_details_supported(
        claim, "Evidence Co FY2026 actual revenue was $7 million.",
    ) is True
    assert claim_details_supported(
        "Evidence Co FY2026 forecast revenue is $7 million.",
        "Evidence Co FY2026 plan forecasts $7 million revenue.",
    ) is True


def test_contract_pipeline_and_unpaid_pilot_qualifiers_do_not_verify_paid_arr_or_customers():
    from utils.evidence_support import claim_details_supported

    assert not claim_details_supported(
        "Evidence Co has $2.4 million contracted ARR.",
        "Evidence Co has $2.4 million in unweighted pipeline opportunity value.",
    )
    assert not claim_details_supported(
        "Evidence Co has 14 paying customers.",
        "Evidence Co has 14 unpaid design-partner pilots.",
    )


def test_different_reporting_period_cannot_corroborate_same_headcount_value():
    from utils.evidence_support import claim_contradiction_supported, claim_details_supported

    claim = "Evidence Co headcount was 18 on July 1, 2025."
    excerpt = "Evidence Co headcount was 18 on January 1, 2025."
    assert not claim_details_supported(claim, excerpt)
    assert not claim_contradiction_supported(claim, excerpt)


def test_recognized_revenue_requires_recognition_qualifier_in_same_value_context():
    from utils.evidence_support import claim_details_supported

    assert not claim_details_supported(
        "Evidence Co recognized revenue was $4 million.",
        "Evidence Co gross merchandise value was $4 million; recognized marketplace revenue after fees was $0.32 million.",
    )


def test_self_reported_linkedin_url_does_not_verify_employment_claim():
    verdict = trust_score_agent._classify_claim_heuristic(
        results=[],
        company_name="Example Co",
        claim_text="The founder was a backend engineer at Stripe.",
        raw_inputs={"linkedin_url": "https://linkedin.com/in/founder"},
    )

    assert verdict["evidence_category"] == "unverifiable"
    assert verdict["source"] is None


def test_scoring_uses_evidence_confidence_separately_from_model_opinion():
    from memory.models import ClaimEvidenceReference, SourceEvidence, TrustClaim
    from memory.scoring import SCORING_FORMULA_VERSION, _trust_component

    record = FounderRecord(name="Founder", company_name="Evidence Co", source_channel="inbound")
    evidence = SourceEvidence(
        source="public_registry",
        title="Registry record",
        url="https://source.example/record",
        content="Evidence Co reported $10m ARR.",
        confidence=0.2,
        provenance="retrieved_observation",
    )
    record.source_evidence.append(evidence)
    record.trust_claims.append(TrustClaim(
        claim_text="Evidence Co has $10m ARR.",
        confidence=0.99,
        evidence_confidence=0.2,
        evidence_category="known_verified",
        evidence_references=[ClaimEvidenceReference(evidence.evidence_id, "reported $10m ARR")],
    ))

    assert SCORING_FORMULA_VERSION == "evidence-grounded-v3"
    # One verified claim on the neutral prior, whatever the search relevance was.
    assert _trust_component(record) == pytest.approx(200 / 3)

    unverifiable = TrustClaim(claim_text="We have a waitlist.", confidence=0.9, evidence_category="unverifiable")
    record.trust_claims.extend([unverifiable] * 5)
    assert _trust_component(record) == pytest.approx(200 / 3)

    # A contradiction counts only with a stored excerpt behind it.
    record.trust_claims.append(TrustClaim(
        claim_text="We have 900 customers.", confidence=0.9, evidence_category="known_verified", contradiction_flag=True,
    ))
    assert _trust_component(record) == pytest.approx(200 / 3)
    record.trust_claims[-1].evidence_references = [ClaimEvidenceReference(evidence.evidence_id, "reported $10m ARR")]
    assert _trust_component(record) == pytest.approx(50.0)


def test_unverifiable_claims_lower_confidence_but_never_the_score():
    from memory.models import TrustClaim
    from memory.scoring import compute_founder_score

    silent = FounderRecord(name="Founder", company_name="Quiet Co", source_channel="inbound")
    claiming = FounderRecord(name="Founder", company_name="Quiet Co", source_channel="inbound")
    claiming.trust_claims = [TrustClaim(claim_text="We have pilots.", confidence=0.9, evidence_category="unverifiable")]
    claiming.build_evidence.tier = "unverifiable"
    compute_founder_score(silent)
    compute_founder_score(claiming)
    assert claiming.founder_score.value == silent.founder_score.value
    assert claiming.founder_score.confidence < silent.founder_score.confidence

    values = []
    for tier in ("unverifiable", "endpoint_reachable", "public_artifact_observed", "human_verified"):
        claiming.build_evidence.tier = tier
        compute_founder_score(claiming)
        values.append(claiming.founder_score.value)
    assert values == sorted(set(values))

from __future__ import annotations

from memory.models import ClaimEvidenceReference, FounderRecord, FounderScoreHistoryEntry, SourceEvidence, TrustClaim
from api.evaluation_persistence import _claim_plan, _json_record
from api.worker import EphemeralEvaluationStore, _completed_stage_keys, _record_from_work, _snapshot


def test_worker_restores_deck_from_private_input_not_checkpoint():
    record = FounderRecord(
        name="Ada Founder",
        company_name="Signal Works",
        source_channel="inbound",
        raw_inputs={"sector": "ai", "deck_text": "large deck body"},
    )
    snapshot = record.to_dict()
    snapshot["raw_inputs"].pop("deck_text")
    work = {
        "input": {
            "founder_name": "Ada Founder",
            "company_name": "Signal Works",
            "deck_text": "private original text",
            "sector": "ai",
            "stage": "seed",
            "geography": "global",
        },
        "stages": {
            "thesis_gate": {"status": "succeeded", "checkpoint": {"record": snapshot}},
            "market_axis": {"status": "partial", "checkpoint": {"record": snapshot}},
        },
    }

    restored = _record_from_work(work)

    assert restored.founder_id == record.founder_id
    assert restored.raw_inputs["deck_text"] == "private original text"
    assert restored.raw_inputs["stage"] == "seed"
    assert _completed_stage_keys(work) == {"thesis_gate"}


def test_checkpoint_and_result_omit_raw_deck_without_mutating_active_record():
    record = FounderRecord(
        name="Ada Founder",
        company_name="Signal Works",
        source_channel="inbound",
        raw_inputs={"deck_text": "CONFIDENTIAL DECK BODY"},
        memo={"problem_and_product": "CONFIDENTIAL DECK BODY"},
    )

    checkpoint = _snapshot(record)
    result = _json_record(record)

    assert record.raw_inputs["deck_text"] == "CONFIDENTIAL DECK BODY"
    assert "CONFIDENTIAL DECK BODY" not in str(checkpoint)
    assert "CONFIDENTIAL DECK BODY" not in str(result)


def test_visual_analysis_is_kept_in_result_without_retaining_rendered_images():
    record = FounderRecord(
        name="Ada Founder", company_name="Signal Works", source_channel="inbound",
        raw_inputs={
            "deck_text": "Deck text",
            "deck_images": ["rendered-image-bytes"],
            "visual_analysis": {
                "status": "succeeded",
                "observations": [{"artifact_id": "artifact-1", "page_number": 7,
                                  "observation": "Chart shows an upward trend; units unclear.",
                                  "provenance": "model_assisted_deck_observation",
                                  "verification_status": "unverified"}],
            },
        },
    )

    checkpoint = _snapshot(record)
    result = _json_record(record)

    assert "rendered-image-bytes" not in str(checkpoint)
    assert "rendered-image-bytes" not in str(result)
    visual = result["raw_inputs"]["visual_analysis"]
    assert visual["observations"][0]["artifact_id"] == "artifact-1"
    assert visual["observations"][0]["page_number"] == 7
    assert visual["observations"][0]["verification_status"] == "unverified"


def test_claim_is_supported_only_by_an_exact_retrieved_evidence_excerpt():
    evidence = SourceEvidence(
        source="public_registry",
        title="Registry result",
        url="https://registry.example/record",
        content="Company reported $2M revenue in 2025.",
        provenance="retrieved_observation",
    )
    claim = TrustClaim(
        claim_text="The company reported $2M revenue in 2025.",
        evidence_category="known_verified",
        evidence_references=[ClaimEvidenceReference(evidence.evidence_id, "Company reported $2M revenue in 2025.")],
    )

    status, source_kind, references = _claim_plan(claim, {evidence.evidence_id: evidence})

    assert (status, source_kind) == ("supported", "retrieved_observation")
    assert len(references) == 1


def test_claim_with_unsupported_excerpt_is_not_verified():
    evidence = SourceEvidence(
        source="founder_submission",
        title="Pitch text",
        url="https://founder.example/pitch",
        content="The company is growing quickly.",
        provenance="founder_assertion",
    )
    claim = TrustClaim(
        claim_text="The company grew 10x.",
        evidence_category="known_verified",
        evidence_references=[ClaimEvidenceReference(evidence.evidence_id, "10x growth")],
    )

    status, source_kind, references = _claim_plan(claim, {evidence.evidence_id: evidence})

    assert status == "unverified"
    assert source_kind == "inference"
    assert references == []


def test_company_only_excerpt_cannot_support_a_revenue_claim():
    evidence = SourceEvidence(
        source="indexed_web_search",
        title="Evidence Co",
        url="https://news.example/evidence-co",
        content="Evidence Co opened a second office in Berlin.",
        provenance="retrieved_observation",
    )
    claim = TrustClaim(
        claim_text="Evidence Co generated $10m ARR in 2025.",
        evidence_category="known_verified",
        evidence_references=[ClaimEvidenceReference(
            evidence.evidence_id, "Evidence Co opened a second office in Berlin."
        )],
    )

    status, _, references = _claim_plan(claim, {evidence.evidence_id: evidence})

    assert status == "unverified"
    assert references == []


def test_matching_amount_does_not_support_a_different_metric():
    evidence = SourceEvidence(
        source="indexed_web_search",
        title="Evidence Co funding",
        url="https://news.example/evidence-co-funding",
        content="Evidence Co raised $10m in 2025.",
        provenance="retrieved_observation",
    )
    claim = TrustClaim(
        claim_text="Evidence Co reported $10m ARR in 2025.",
        evidence_category="known_verified",
        evidence_references=[ClaimEvidenceReference(
            evidence.evidence_id, "Evidence Co raised $10m in 2025."
        )],
    )

    status, _, references = _claim_plan(claim, {evidence.evidence_id: evidence})

    assert status == "unverified"
    assert references == []


def test_matching_amount_and_metric_wording_can_support_a_claim():
    evidence = SourceEvidence(
        source="indexed_web_search",
        title="Evidence Co revenue",
        url="https://news.example/evidence-co-revenue",
        content="Evidence Co reported $10 million in annual recurring revenue for 2025.",
        provenance="retrieved_observation",
    )
    claim = TrustClaim(
        claim_text="Evidence Co had $10m ARR in 2025.",
        evidence_category="known_verified",
        evidence_references=[ClaimEvidenceReference(
            evidence.evidence_id, "Evidence Co reported $10 million in annual recurring revenue for 2025."
        )],
    )

    status, source_kind, references = _claim_plan(claim, {evidence.evidence_id: evidence})

    assert (status, source_kind) == ("supported", "retrieved_observation")
    assert len(references) == 1


def test_direct_same_metric_numeric_conflict_can_be_persisted_as_contradicted():
    evidence = SourceEvidence(
        source="indexed_web_search",
        title="Evidence Co revenue",
        url="https://news.example/evidence-co-revenue",
        content="Evidence Co reported $5m in annual recurring revenue for 2025.",
        provenance="retrieved_observation",
    )
    claim = TrustClaim(
        claim_text="Evidence Co had $10m ARR in 2025.",
        evidence_category="known_verified",
        contradiction_flag=True,
        evidence_references=[ClaimEvidenceReference(
            evidence.evidence_id, "Evidence Co reported $5m in annual recurring revenue for 2025."
        )],
    )

    status, source_kind, references = _claim_plan(claim, {evidence.evidence_id: evidence})

    assert (status, source_kind) == ("contradicted", "retrieved_observation")
    assert len(references) == 1


def test_contradiction_requires_same_entity_and_metric_not_only_an_amount():
    evidence = SourceEvidence(
        source="indexed_web_search",
        title="Evidence Co funding",
        url="https://news.example/evidence-co-funding",
        content="Evidence Co raised $5m in 2025.",
        provenance="retrieved_observation",
    )
    claim = TrustClaim(
        claim_text="Evidence Co had $10m ARR in 2025.",
        evidence_category="known_verified",
        contradiction_flag=True,
        evidence_references=[ClaimEvidenceReference(
            evidence.evidence_id, "Evidence Co raised $5m in 2025."
        )],
    )

    status, _, references = _claim_plan(claim, {evidence.evidence_id: evidence})

    assert status == "unverified"
    assert references == []


def test_company_only_excerpt_cannot_contradict_a_revenue_claim():
    evidence = SourceEvidence(
        source="indexed_web_search",
        title="Evidence Co launch",
        url="https://news.example/evidence-co-launch",
        content="Evidence Co opened a second office in Berlin.",
        provenance="retrieved_observation",
    )
    claim = TrustClaim(
        claim_text="Evidence Co had $10m ARR in 2025.",
        evidence_category="known_verified",
        contradiction_flag=True,
        evidence_references=[ClaimEvidenceReference(
            evidence.evidence_id, "Evidence Co opened a second office in Berlin."
        )],
    )

    status, _, references = _claim_plan(claim, {evidence.evidence_id: evidence})

    assert status == "unverified"
    assert references == []


def test_ephemeral_store_keeps_immutable_evaluation_score_history():
    previous = FounderRecord(name="Ada Founder", company_name="Signal Works", source_channel="inbound")
    previous.founder_id = "persistent-founder-id"
    previous.first_seen_at = "2026-01-01T00:00:00+00:00"
    previous.founder_score.history = [
        FounderScoreHistoryEntry(timestamp="2026-01-02T00:00:00+00:00", value=58.0, context="initial run")
    ]
    current = FounderRecord(name="Ada Founder", company_name="Signal Works", source_channel="inbound")
    current.assessment_status = "succeeded"
    current.founder_score.value = 72.0

    stored = EphemeralEvaluationStore(previous).upsert(current, "reevaluation")

    assert stored.founder_id == "persistent-founder-id"
    assert stored.first_seen_at == previous.first_seen_at
    assert [entry.value for entry in stored.founder_score.history] == [58.0, 72.0]


def test_worker_resumes_from_the_newest_snapshot_whatever_its_stage():
    from datetime import datetime, timedelta, timezone

    def stage(value: float, minute: int | None) -> dict:
        record = FounderRecord(name="Ada", company_name="Signal Works", source_channel="inbound")
        record.founder_score.value = value
        at = None if minute is None else datetime(2026, 12, 31, tzinfo=timezone.utc) + timedelta(minutes=minute)
        return {"status": "succeeded", "checkpoint": {"record": record.to_dict()}, "checkpointed_at": at}

    intake = {"founder_name": "Ada", "company_name": "Signal Works"}

    def restored(stages: dict) -> float:
        return _record_from_work({"input": intake, "stages": stages}).founder_score.value

    # The score is computed after the adversarial review and used to be lost here.
    assert restored({"adversarial": stage(50, 1), "composite_score": stage(71, 2)}) == 71
    # A stage that ran again on a second attempt is newer than the stages after it.
    assert restored({"market_axis": stage(64, 9), "trust_score": stage(50, 3)}) == 64
    # Rows saved before times were recorded fall back to the running order.
    assert restored({"composite_score": stage(71, None), "adversarial": stage(50, None)}) == 71


def test_a_trend_needs_another_deck_scored_the_same_way():
    from agents.contracts import PROMPT_VERSION
    from api.worker import _shows_a_trend
    from memory.scoring import SCORING_FORMULA_VERSION, compute_founder_score, deck_fingerprint
    from utils.openai_client import MODEL

    def deck(text):
        return FounderRecord(name="Ada", company_name="Signal Works", source_channel="inbound",
                             raw_inputs={"deck_text": text})

    metadata = {"score_formula_version": SCORING_FORMULA_VERSION, "prompt_version": PROMPT_VERSION,
                "model_version": MODEL, "deck_fingerprint": deck_fingerprint(deck("Revenue: 420"))}
    previous = {"assessment_status": "succeeded", "run_metadata": metadata}

    assert _shows_a_trend(previous, deck("Revenue: 900"))
    assert not _shows_a_trend(previous, deck("Revenue:\n 420"))
    assert not _shows_a_trend({**previous, "assessment_status": "partial"}, deck("Revenue: 900"))
    for key in metadata:
        assert not _shows_a_trend({**previous, "run_metadata": {**metadata, key: None}}, deck("Revenue: 900"))

    record = deck("Revenue: 900")
    for change, trend in ((4, "stable"), (6, "declining"), (-6, "improving")):
        compute_founder_score(record)
        compute_founder_score(record, previous_value=record.founder_score.value + change)
        assert record.founder_score.trend == trend

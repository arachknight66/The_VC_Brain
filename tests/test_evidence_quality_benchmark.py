from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from scripts.evidence_quality_benchmark import DatasetError, score_dataset

DATASET = Path(__file__).parents[1] / "data" / "evidence_benchmark" / "synthetic_examples.json"


def load_fixture():
    return json.loads(DATASET.read_text(encoding="utf-8"))


def _single_claim_dataset(*, spans=None, predicted_excerpt="Twelve customers renewed."):
    claim = {
        "claim_id": "claim-1",
        "text": "Twelve customers renewed.",
        "supporting_evidence_ids": ["e1"],
        "contradicting_evidence_ids": [],
        "contradiction_spans": [],
        "supporting_spans": spans if spans is not None else [
            {"evidence_id": "e1", "excerpt": "Twelve customers renewed."}
        ],
        "ground_truth_verified": True,
        "ground_truth_contradiction": False,
        "predicted_verified": True,
        "predicted_contradiction": False,
        "predicted_references": [
            {"evidence_id": "e1", "supporting_excerpt": predicted_excerpt}
        ],
    }
    return {
        "dataset_name": "span validation fixture",
        "dataset_type": "synthetic_fixture",
        "decks": [{
            "deck_id": "deck-1",
            "evidence": [{
                "evidence_id": "e1",
                "content": "Twelve customers renewed. The founder forecasts 80 more.",
            }],
            "claims": [claim],
        }],
    }


def set_perfect_predictions(dataset):
    for deck in dataset["decks"]:
        for claim in deck["claims"]:
            claim["predicted_verified"] = claim["ground_truth_verified"]
            claim["predicted_contradiction"] = claim["ground_truth_contradiction"]
            claim["predicted_references"] = []
            if claim["ground_truth_verified"]:
                claim["predicted_references"] = [
                    {"evidence_id": span["evidence_id"], "supporting_excerpt": span["excerpt"]}
                    for span in claim["supporting_spans"]
                ]
            elif claim["ground_truth_contradiction"]:
                claim["predicted_references"] = [
                    {"evidence_id": span["evidence_id"], "supporting_excerpt": span["excerpt"]}
                    for span in claim["contradiction_spans"]
                ]
            claim["predicted_contradiction"] = claim["ground_truth_contradiction"]


def test_synthetic_fixture_reports_metrics_and_does_not_claim_held_out_gate():
    report = score_dataset(load_fixture())

    assert report["sample_size"] == {"decks": 50, "claims": 50}
    assert report["metrics"]["unsupported_citation_rate"] == {
        "value": 32 / 47, "unsupported_citations": 32, "citations": 47,
        "excerpt_outside_supporting_span": 0,
    }
    assert report["metrics"]["verified_claim_precision"] == {
        "value": 12 / 46, "true_verified_predictions": 12, "verified_predictions": 46
    }
    assert report["metrics"]["contradiction_recall"] == {
        "value": 0.0, "contradictions_detected": 0, "actual_contradictions": 8
    }
    assert report["metrics"]["contradiction_precision"] == {
        "value": 0.0, "grounded_contradiction_predictions": 0, "contradiction_predictions": 2
    }
    assert report["held_out_50_deck_gate"] == {
        "required_decks": 50,
        "observed_decks": 50,
        "minimum_deck_count_met": True,
        "independently_annotated": False,
        "predictions_frozen": False,
        "eligible_dataset_type": False,
        "permission_confirmed": None,
        "threshold_version": "vc-evidence-release-v1",
        "quality_thresholds_met": False,
        "registered_release_approval": None,
        "complete": False,
    }
    assert "not a held-out evaluation" in report["limitations"][0]
    assert "do not establish real-world thresholds" in report["limitations"][2]


def test_verified_precision_requires_a_span_aligned_support_citation():
    dataset = _single_claim_dataset()
    dataset["decks"][0]["claims"][0]["predicted_references"] = []

    metric = score_dataset(dataset)["metrics"]["verified_claim_precision"]

    assert metric == {"value": 0.0, "true_verified_predictions": 0, "verified_predictions": 1}


def test_contradiction_recall_requires_cited_annotated_counter_evidence():
    dataset = {
        "dataset_name": "contradiction fixture", "dataset_type": "synthetic",
        "decks": [{"deck_id": "d1", "evidence": [{"evidence_id": "e1", "content": "Actual output was 2 units."}],
                   "claims": [{
                       "claim_id": "c1", "text": "Actual output was 10 units.",
                       "supporting_evidence_ids": [], "supporting_spans": [],
                       "contradicting_evidence_ids": ["e1"],
                       "contradiction_spans": [{"evidence_id": "e1", "excerpt": "Actual output was 2 units."}],
                       "ground_truth_verified": False, "ground_truth_contradiction": True,
                       "predicted_verified": False, "predicted_contradiction": True,
                       "predicted_references": [],
                   }]}],
    }

    assert score_dataset(dataset)["metrics"]["contradiction_recall"]["value"] == 0.0
    dataset["decks"][0]["claims"][0]["predicted_references"] = [
        {"evidence_id": "e1", "supporting_excerpt": "Actual output was 2 units."}
    ]
    assert score_dataset(dataset)["metrics"]["contradiction_recall"]["value"] == 1.0


def test_contradiction_labels_require_counter_evidence_and_exclude_verified_truth():
    dataset = {
        "dataset_name": "missing contradiction annotation", "dataset_type": "synthetic",
        "decks": [{"deck_id": "d1", "evidence": [{"evidence_id": "e1", "content": "Actual output was 2 units."}],
                   "claims": [{
                       "claim_id": "c1", "text": "Actual output was 10 units.",
                       "supporting_evidence_ids": [], "supporting_spans": [],
                       "contradicting_evidence_ids": [], "contradiction_spans": [],
                       "ground_truth_verified": False, "ground_truth_contradiction": True,
                       "predicted_verified": False, "predicted_contradiction": True,
                       "predicted_references": [],
                   }]}],
    }
    with pytest.raises(DatasetError, match="requires contradicting evidence"):
        score_dataset(dataset)

    claim = dataset["decks"][0]["claims"][0]
    claim["ground_truth_contradiction"] = True
    claim["ground_truth_verified"] = True
    claim["supporting_evidence_ids"] = ["e1"]
    claim["supporting_spans"] = [{"evidence_id": "e1", "excerpt": "Actual output was 2 units."}]
    with pytest.raises(DatasetError, match="cannot be both verified and contradicted"):
        score_dataset(dataset)


def test_held_out_gate_requires_deck_count_independent_labels_and_frozen_predictions():
    dataset = load_fixture()
    dataset["independently_annotated"] = True
    dataset["predictions_frozen"] = True

    report = score_dataset(dataset)
    assert report["held_out_50_deck_gate"]["complete"] is False
    assert report["held_out_50_deck_gate"]["quality_thresholds_met"] is False
    assert report["held_out_50_deck_gate"]["threshold_version"]

    dataset["decks"] = dataset["decks"][:-1]
    report = score_dataset(dataset)
    assert report["held_out_50_deck_gate"]["minimum_deck_count_met"] is False
    assert report["held_out_50_deck_gate"]["complete"] is False


def test_held_out_gate_requires_every_versioned_quality_threshold():
    dataset = load_fixture()
    dataset["dataset_type"] = "synthetic"
    dataset["independently_annotated"] = True
    dataset["predictions_frozen"] = True
    set_perfect_predictions(dataset)

    passing_report = score_dataset(dataset)
    assert passing_report["held_out_50_deck_gate"]["quality_thresholds_met"] is True
    assert passing_report["held_out_50_deck_gate"]["complete"] is False
    fingerprint = __import__("hashlib").sha256(
        json.dumps(dataset, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    approval = {
        "schema_version": 1,
        "approved_datasets": [{
            "dataset_name": dataset["dataset_name"], "sha256": fingerprint,
            "approved_by": "independent-reviewer", "approved_at": "2026-11-16",
            "review_record": "review-123",
        }],
    }
    assert score_dataset(dataset, release_registry=approval)["held_out_50_deck_gate"]["complete"] is True

    malformed_approval = copy.deepcopy(approval)
    malformed_approval["approved_datasets"][0]["approved_at"] = "2026-W47-1"
    malformed_report = score_dataset(dataset, release_registry=malformed_approval)
    assert malformed_report["held_out_50_deck_gate"]["registered_release_approval"] is None
    assert malformed_report["held_out_50_deck_gate"]["complete"] is False

    false_deck, false_claim = next(
        (deck, claim) for deck in dataset["decks"] for claim in deck["claims"]
        if not claim["ground_truth_verified"] and deck["evidence"]
    )
    false_claim["predicted_references"] = [{
        "evidence_id": false_deck["evidence"][0]["evidence_id"],
        "supporting_excerpt": false_deck["evidence"][0]["content"],
    }]
    unsupported_report = score_dataset(dataset)
    assert unsupported_report["held_out_50_deck_gate"]["quality_thresholds_met"] is False
    assert unsupported_report["held_out_50_deck_gate"]["complete"] is False
    assert score_dataset(dataset, release_registry=approval)["held_out_50_deck_gate"]["complete"] is False


def test_held_out_gate_requires_permitted_deck_permission_or_synthetic_source():
    dataset = load_fixture()
    dataset["independently_annotated"] = True
    dataset["predictions_frozen"] = True
    set_perfect_predictions(dataset)
    dataset["dataset_type"] = "permitted"

    report = score_dataset(dataset)
    assert report["held_out_50_deck_gate"]["permission_confirmed"] is False
    assert report["held_out_50_deck_gate"]["complete"] is False

    dataset["permission_confirmed"] = True
    assert score_dataset(dataset)["held_out_50_deck_gate"]["complete"] is False

    dataset["dataset_type"] = "unknown"
    assert score_dataset(dataset)["held_out_50_deck_gate"]["eligible_dataset_type"] is False
    assert score_dataset(dataset)["held_out_50_deck_gate"]["complete"] is False


def test_synthetic_fixture_cannot_satisfy_held_out_gate_with_self_declared_provenance():
    dataset = load_fixture()
    dataset["independently_annotated"] = True
    dataset["predictions_frozen"] = True
    set_perfect_predictions(dataset)

    report = score_dataset(dataset)

    assert report["held_out_50_deck_gate"]["quality_thresholds_met"] is True
    assert report["held_out_50_deck_gate"]["eligible_dataset_type"] is False
    assert report["held_out_50_deck_gate"]["complete"] is False


@pytest.mark.parametrize("bad_reference", [
    {"evidence_id": "a1"},
    {"evidence_id": "missing", "supporting_excerpt": "quoted text"},
    {"evidence_id": "a1", "supporting_excerpt": "invented excerpt"},
])
def test_incomplete_or_unverifiable_reference_fails_closed(bad_reference):
    dataset = copy.deepcopy(load_fixture())
    dataset["decks"][0]["claims"][0]["predicted_references"] = [bad_reference]

    with pytest.raises(DatasetError):
        score_dataset(dataset)


def test_excerpt_inside_supporting_document_but_outside_annotated_span_is_unsupported():
    report = score_dataset(_single_claim_dataset(predicted_excerpt="founder forecasts 80 more"))

    citation_metric = report["metrics"]["unsupported_citation_rate"]
    assert citation_metric["unsupported_citations"] == 1
    assert citation_metric["excerpt_outside_supporting_span"] == 1
    assert citation_metric["value"] == 1.0


def test_supporting_span_must_be_a_literal_excerpt_of_its_evidence():
    dataset = _single_claim_dataset(
        spans=[{"evidence_id": "e1", "excerpt": "eighty renewed customers"}]
    )

    with pytest.raises(DatasetError, match="supporting span is absent"):
        score_dataset(dataset)


def test_every_supporting_evidence_id_requires_a_claim_specific_span():
    dataset = _single_claim_dataset(spans=[])

    with pytest.raises(DatasetError, match="must have an annotated supporting span"):
        score_dataset(dataset)


def test_verified_ground_truth_requires_supporting_evidence():
    dataset = _single_claim_dataset(spans=[])
    claim = dataset["decks"][0]["claims"][0]
    claim["supporting_evidence_ids"] = []

    with pytest.raises(DatasetError, match="verified ground truth requires supporting evidence"):
        score_dataset(dataset)

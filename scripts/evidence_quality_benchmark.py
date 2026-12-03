#!/usr/bin/env python3
"""Score annotated evidence-quality examples without making live model calls.

Dataset format and limitations are documented in the emitted report. Incomplete
or dangling citation references are rejected rather than silently scored.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any


class DatasetError(ValueError):
    pass


QUALITY_THRESHOLD_VERSION = "vc-evidence-release-v1"
QUALITY_THRESHOLDS = {
    "unsupported_citation_rate_max": 0.0,
    "verified_claim_precision_min": 0.95,
    "contradiction_recall_min": 0.80,
}


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise DatasetError(message)


def _dataset_fingerprint(dataset: dict[str, Any]) -> str:
    canonical = json.dumps(dataset, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _registered_release_approval(dataset: dict[str, Any], registry: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(registry, dict) or registry.get("schema_version") != 1:
        return None
    entries = registry.get("approved_datasets")
    if not isinstance(entries, list):
        return None
    fingerprint = _dataset_fingerprint(dataset)
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if entry.get("dataset_name") != dataset.get("dataset_name") or entry.get("sha256") != fingerprint:
            continue
        if not all(isinstance(entry.get(field), str) and entry[field].strip()
                   for field in ("approved_by", "approved_at", "review_record")):
            continue
        try:
            approval_date = date.fromisoformat(entry["approved_at"])
        except ValueError:
            continue
        if approval_date.isoformat() != entry["approved_at"]:
            continue
        return {"approved_by": entry["approved_by"], "approved_at": entry["approved_at"],
                "review_record": entry["review_record"], "sha256": fingerprint}
    return None


def score_dataset(dataset: dict[str, Any], release_registry: dict[str, Any] | None = None) -> dict[str, Any]:
    _require(isinstance(dataset, dict), "dataset must be an object")
    decks = dataset.get("decks")
    _require(isinstance(decks, list) and decks, "dataset.decks must be a non-empty list")
    deck_ids: set[str] = set()
    claim_ids: set[str] = set()
    citations = unsupported = verified_predictions = verified_true = 0
    contradiction_predictions = contradiction_true_predictions = 0
    excerpt_outside_supporting_span_count = 0
    contradiction_truths = contradiction_hits = 0

    for deck in decks:
        _require(isinstance(deck, dict), "each deck must be an object")
        deck_id = deck.get("deck_id")
        _require(isinstance(deck_id, str) and deck_id and deck_id not in deck_ids,
                 "deck_id must be a unique non-empty string")
        deck_ids.add(deck_id)
        evidence = deck.get("evidence")
        claims = deck.get("claims")
        _require(isinstance(evidence, list) and isinstance(claims, list),
                 f"deck {deck_id}: evidence and claims must be lists")
        evidence_by_id: dict[str, str] = {}
        for item in evidence:
            _require(isinstance(item, dict), f"deck {deck_id}: evidence entry must be an object")
            evidence_id, content = item.get("evidence_id"), item.get("content")
            _require(isinstance(evidence_id, str) and evidence_id and evidence_id not in evidence_by_id,
                     f"deck {deck_id}: evidence_id must be unique and non-empty")
            _require(isinstance(content, str) and content, f"deck {deck_id}: evidence content is required")
            evidence_by_id[evidence_id] = content
        for claim in claims:
            _require(isinstance(claim, dict), f"deck {deck_id}: claim must be an object")
            claim_id = claim.get("claim_id")
            _require(isinstance(claim_id, str) and claim_id and claim_id not in claim_ids,
                     "claim_id must be unique and non-empty across the dataset")
            claim_ids.add(claim_id)
            _require(isinstance(claim.get("text"), str) and claim["text"],
                     f"claim {claim_id}: text is required")
            supported_ids = claim.get("supporting_evidence_ids")
            _require(isinstance(supported_ids, list) and all(
                isinstance(i, str) and i in evidence_by_id for i in supported_ids
            ), f"claim {claim_id}: supporting_evidence_ids must reference existing evidence")
            truth_verified = claim.get("ground_truth_verified")
            if truth_verified is True:
                _require(bool(supported_ids),
                         f"claim {claim_id}: verified ground truth requires supporting evidence")
            spans = claim.get("supporting_spans")
            _require(isinstance(spans, list), f"claim {claim_id}: supporting_spans must be a list")
            spans_by_evidence: dict[str, list[str]] = {}
            for span in spans:
                _require(
                    isinstance(span, dict)
                    and isinstance(span.get("evidence_id"), str)
                    and isinstance(span.get("excerpt"), str)
                    and span["excerpt"].strip(),
                    f"claim {claim_id}: every supporting span needs evidence_id and non-empty excerpt",
                )
                span_evidence_id = span["evidence_id"]
                _require(
                    span_evidence_id in evidence_by_id,
                    f"claim {claim_id}: supporting span points to unknown evidence {span_evidence_id!r}",
                )
                _require(
                    span["excerpt"] in evidence_by_id[span_evidence_id],
                    f"claim {claim_id}: supporting span is absent from referenced evidence",
                )
                _require(
                    span_evidence_id in supported_ids,
                    f"claim {claim_id}: supporting span evidence must appear in supporting_evidence_ids",
                )
                spans_by_evidence.setdefault(span_evidence_id, []).append(span["excerpt"])
            _require(
                set(supported_ids) <= set(spans_by_evidence),
                f"claim {claim_id}: every supporting_evidence_id must have an annotated supporting span",
            )
            contradicting_ids = claim.get("contradicting_evidence_ids")
            contradiction_spans = claim.get("contradiction_spans")
            _require(isinstance(contradicting_ids, list) and all(
                isinstance(i, str) and i in evidence_by_id for i in contradicting_ids
            ), f"claim {claim_id}: contradicting_evidence_ids must reference existing evidence")
            _require(isinstance(contradiction_spans, list),
                     f"claim {claim_id}: contradiction_spans must be a list")
            contradiction_spans_by_evidence: dict[str, list[str]] = {}
            for span in contradiction_spans:
                _require(
                    isinstance(span, dict)
                    and isinstance(span.get("evidence_id"), str)
                    and isinstance(span.get("excerpt"), str)
                    and span["excerpt"].strip(),
                    f"claim {claim_id}: every contradiction span needs evidence_id and non-empty excerpt",
                )
                span_evidence_id = span["evidence_id"]
                _require(span_evidence_id in evidence_by_id,
                         f"claim {claim_id}: contradiction span points to unknown evidence")
                _require(span["excerpt"] in evidence_by_id[span_evidence_id],
                         f"claim {claim_id}: contradiction span is absent from referenced evidence")
                _require(span_evidence_id in contradicting_ids,
                         f"claim {claim_id}: contradiction span evidence must appear in contradicting_evidence_ids")
                contradiction_spans_by_evidence.setdefault(span_evidence_id, []).append(span["excerpt"])
            _require(set(contradicting_ids) <= set(contradiction_spans_by_evidence),
                     f"claim {claim_id}: every contradicting_evidence_id needs an annotated span")
            contradiction_truth = claim.get("ground_truth_contradiction")
            _require(not (truth_verified is True and contradiction_truth is True),
                     f"claim {claim_id}: a claim cannot be both verified and contradicted")
            if contradiction_truth is True:
                _require(bool(contradicting_ids),
                         f"claim {claim_id}: contradictory ground truth requires contradicting evidence")
            predicted_verified = claim.get("predicted_verified")
            predicted_contradiction = claim.get("predicted_contradiction")
            _require(all(isinstance(v, bool) for v in (
                truth_verified, contradiction_truth, predicted_verified, predicted_contradiction
            )), f"claim {claim_id}: ground truth and predictions must be booleans")
            refs = claim.get("predicted_references")
            _require(isinstance(refs, list), f"claim {claim_id}: predicted_references must be a list")
            excerpt_outside_supporting_span = 0
            has_valid_support_reference = False
            has_valid_contradiction_reference = False
            for ref in refs:
                _require(isinstance(ref, dict) and isinstance(ref.get("evidence_id"), str)
                         and isinstance(ref.get("supporting_excerpt"), str)
                         and ref["supporting_excerpt"].strip(),
                         f"claim {claim_id}: every reference needs evidence_id and non-empty supporting_excerpt")
                evidence_id = ref["evidence_id"]
                _require(evidence_id in evidence_by_id,
                         f"claim {claim_id}: reference points to unknown evidence {evidence_id!r}")
                _require(ref["supporting_excerpt"] in evidence_by_id[evidence_id],
                         f"claim {claim_id}: supporting excerpt is absent from referenced evidence")
                citations += 1
                excerpt_is_annotated_support = any(
                    ref["supporting_excerpt"] in span
                    for span in spans_by_evidence.get(evidence_id, [])
                )
                excerpt_is_annotated_contradiction = any(
                    ref["supporting_excerpt"] in span
                    for span in contradiction_spans_by_evidence.get(evidence_id, [])
                )
                valid_support = evidence_id in supported_ids and truth_verified and excerpt_is_annotated_support
                valid_contradiction = (
                    evidence_id in contradicting_ids and contradiction_truth and excerpt_is_annotated_contradiction
                )
                has_valid_support_reference = has_valid_support_reference or valid_support
                has_valid_contradiction_reference = has_valid_contradiction_reference or valid_contradiction
                if evidence_id in supported_ids and truth_verified and not excerpt_is_annotated_support:
                    excerpt_outside_supporting_span += 1
                if not valid_support and not valid_contradiction:
                    unsupported += 1
            excerpt_outside_supporting_span_count += excerpt_outside_supporting_span
            if predicted_verified:
                verified_predictions += 1
                if truth_verified and has_valid_support_reference:
                    verified_true += 1
            if contradiction_truth:
                contradiction_truths += 1
                if predicted_contradiction and has_valid_contradiction_reference:
                    contradiction_hits += 1
            if predicted_contradiction:
                contradiction_predictions += 1
                if contradiction_truth and has_valid_contradiction_reference:
                    contradiction_true_predictions += 1

    claim_count = len(claim_ids)
    metrics = {
        "unsupported_citation_rate": {
            "value": unsupported / citations if citations else None,
            "unsupported_citations": unsupported, "citations": citations,
            "excerpt_outside_supporting_span": excerpt_outside_supporting_span_count,
        },
        "verified_claim_precision": {
            "value": verified_true / verified_predictions if verified_predictions else None,
            "true_verified_predictions": verified_true, "verified_predictions": verified_predictions,
        },
        "contradiction_recall": {
            "value": contradiction_hits / contradiction_truths if contradiction_truths else None,
            "contradictions_detected": contradiction_hits, "actual_contradictions": contradiction_truths,
        },
        "contradiction_precision": {
            "value": (contradiction_true_predictions / contradiction_predictions
                      if contradiction_predictions else None),
            "grounded_contradiction_predictions": contradiction_true_predictions,
            "contradiction_predictions": contradiction_predictions,
        },
    }
    metric_values = {name: detail["value"] for name, detail in metrics.items()}
    threshold_results = {
        "unsupported_citation_rate": (
            metric_values["unsupported_citation_rate"] is not None
            and metric_values["unsupported_citation_rate"] <= QUALITY_THRESHOLDS["unsupported_citation_rate_max"]
        ),
        "verified_claim_precision": (
            metric_values["verified_claim_precision"] is not None
            and metric_values["verified_claim_precision"] >= QUALITY_THRESHOLDS["verified_claim_precision_min"]
        ),
        "contradiction_recall": (
            metric_values["contradiction_recall"] is not None
            and metric_values["contradiction_recall"] >= QUALITY_THRESHOLDS["contradiction_recall_min"]
        ),
    }
    quality_thresholds_met = all(threshold_results.values())
    dataset_type = dataset.get("dataset_type", "unspecified")
    eligible_dataset_type = dataset_type in {"synthetic", "permitted"}
    release_approval = _registered_release_approval(dataset, release_registry)
    return {
        "dataset_name": dataset.get("dataset_name", "unnamed"),
        "dataset_type": dataset_type,
        "sample_size": {"decks": len(deck_ids), "claims": claim_count},
        "metrics": metrics,
        "acceptance_thresholds": {
            "version": QUALITY_THRESHOLD_VERSION,
            "criteria": QUALITY_THRESHOLDS,
            "results": threshold_results,
            "complete": quality_thresholds_met,
        },
        # Deck count alone is not evidence of a held-out evaluation. The
        # checked-in illustrative fixture can report metrics but is not a
        # registered dataset for release-gate eligibility.
        "held_out_50_deck_gate": {
            "required_decks": 50,
            "observed_decks": len(deck_ids),
            "minimum_deck_count_met": len(deck_ids) >= 50,
            "independently_annotated": dataset.get("independently_annotated") is True,
            "predictions_frozen": dataset.get("predictions_frozen") is True,
            "eligible_dataset_type": eligible_dataset_type,
            "permission_confirmed": (
                dataset.get("permission_confirmed") is True
                if dataset_type == "permitted" else None
            ),
            "threshold_version": QUALITY_THRESHOLD_VERSION,
            "quality_thresholds_met": quality_thresholds_met,
            "registered_release_approval": release_approval,
            "complete": (
                len(deck_ids) >= 50
                and dataset.get("independently_annotated") is True
                and dataset.get("predictions_frozen") is True
                and eligible_dataset_type
                and (dataset_type != "permitted" or dataset.get("permission_confirmed") is True)
                and release_approval is not None
                and quality_thresholds_met
            ),
        },
        "limitations": dataset.get("limitations", [
            "This score covers only the supplied annotations and predictions.",
            "It does not establish generalization, causal quality, or production performance.",
            "Support and contradiction references are checked against claim-specific annotated spans; this does not judge semantic entailment, source quality, temporal validity, or arithmetic correctness.",
            "A held-out 50-deck evaluation requires at least 50 independently annotated permitted or synthetic decks and frozen predictions.",
            f"The {QUALITY_THRESHOLD_VERSION} quality thresholds require zero unsupported citations, at least 95% verified-claim precision, and at least 80% contradiction recall.",
            "Dataset declarations do not prove annotation independence, prediction freezing, or permissions. Release completion also requires an out-of-band approval registry entry matching the full dataset SHA-256; maintain that registry through an independent review process.",
        ]),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path, help="Annotated JSON dataset")
    parser.add_argument("--output", type=Path, help="Write JSON report here (default: stdout)")
    parser.add_argument("--release-registry", type=Path,
                        help="Out-of-band reviewer registry JSON; without it, the held-out release gate stays incomplete")
    args = parser.parse_args()
    try:
        dataset = json.loads(args.dataset.read_text(encoding="utf-8"))
        registry = json.loads(args.release_registry.read_text(encoding="utf-8")) if args.release_registry else None
        report = score_dataset(dataset, release_registry=registry)
    except (OSError, json.JSONDecodeError, DatasetError) as exc:
        parser.error(str(exc))
    output = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.write_text(output, encoding="utf-8")
    else:
        print(output, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Prepare and fingerprint a held-out 50+ deck evidence benchmark dataset (Phase 6 Track C).

Computes the canonical SHA-256 fingerprint expected by ``scripts/evidence_quality_benchmark.py``
and emits a template reviewer-approval registry JSON entry for out-of-band governance sign-off.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date
from pathlib import Path


def canonical_dataset_sha256(dataset_path: Path) -> tuple[str, dict]:
    data = json.loads(dataset_path.read_text(encoding="utf-8"))
    canonical = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest(), data


def build_registry_entry(
    *,
    dataset_name: str,
    sha256_hex: str,
    reviewer: str,
    review_record: str,
    approved_at: str | None = None,
) -> dict:
    return {
        "schema_version": 1,
        "approved_datasets": [
            {
                "dataset_name": dataset_name,
                "sha256": sha256_hex,
                "approved_by": reviewer,
                "approved_at": approved_at or date.today().isoformat(),
                "review_record": review_record,
            }
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path, help="Path to the held-out benchmark JSON dataset")
    parser.add_argument("--dataset-name", default="held-out-v1")
    parser.add_argument("--reviewer", default="PENDING_INDEPENDENT_REVIEWER")
    parser.add_argument("--review-record", default="AUDIT-TICKET-TBD")
    parser.add_argument("--write-registry", type=Path, default=None)
    args = parser.parse_args()

    digest, data = canonical_dataset_sha256(args.dataset)
    examples = data.get("examples") or data.get("scenarios") or []
    print(f"Dataset: {args.dataset}")
    print(f"Scenario count: {len(examples)} (minimum release gate: 50)")
    print(f"Canonical SHA-256: {digest}")

    registry = build_registry_entry(
        dataset_name=args.dataset_name,
        sha256_hex=digest,
        reviewer=args.reviewer,
        review_record=args.review_record,
    )
    if args.write_registry:
        args.write_registry.write_text(json.dumps(registry, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote approval registry template to {args.write_registry}")


if __name__ == "__main__":
    main()

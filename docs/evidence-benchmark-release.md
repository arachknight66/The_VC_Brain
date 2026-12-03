# Evidence benchmark release approval

`scripts/evidence_quality_benchmark.py` scores the supplied annotations, but a dataset cannot approve itself. The held-out release gate stays incomplete unless the operator supplies a separate reviewer registry whose entry matches the SHA-256 fingerprint of the complete dataset JSON.

Each claim must provide `supporting_evidence_ids` with literal `supporting_spans` and `contradicting_evidence_ids` with literal `contradiction_spans` (empty lists when absent). A citation counts as grounded only when it falls inside the annotated span for the correct relation. Verified-claim precision requires a cited support span; contradiction precision and recall require a cited contradiction span. The harness still does not evaluate semantic entailment, temporal validity, source quality, or production model outputs.

Run the metric report without approval first:

```bash
python -m scripts.evidence_quality_benchmark data/evidence_benchmark/held_out.json
```

After independent review verifies the deck count, annotation process, frozen predictions, permissions, and review record, maintain an operator-controlled registry outside the dataset file:

```json
{
  "schema_version": 1,
  "approved_datasets": [
    {
      "dataset_name": "held-out-v1",
      "sha256": "<sha256 of the full canonical dataset JSON>",
      "approved_by": "reviewer identifier",
      "approved_at": "YYYY-MM-DD",
      "review_record": "audit or review record identifier"
    }
  ]
}
```

Compute the fingerprint using the same canonical JSON encoding as the harness:

```bash
python -c 'import hashlib,json,pathlib,sys; d=json.loads(pathlib.Path(sys.argv[1]).read_text()); s=json.dumps(d,ensure_ascii=False,sort_keys=True,separators=(",",":")); print(hashlib.sha256(s.encode("utf-8")).hexdigest())' data/evidence_benchmark/held_out.json
```

Then score against the approved registry:

```bash
python -m scripts.evidence_quality_benchmark data/evidence_benchmark/held_out.json \
  --release-registry /secure/release/evidence-benchmark-approvals.json
```

Any dataset edit invalidates the matching approval and requires review again. Keep the registry under separate release-owner control; the harness checks the fingerprint and required audit fields but does not authenticate reviewers, timestamp integrity, or registry custody. A passing report is evidence for the reviewed dataset version only and does not establish generalization or production quality.

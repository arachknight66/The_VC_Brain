from datetime import datetime, timezone

from api.exporting import build_ic_markdown, build_ic_pdf


def sample_package() -> str:
    return build_ic_markdown(
        company_name="Signal Works",
        evaluation={
            "evaluation_id": "eval-123",
            "run_number": 2,
            "status": "partial",
            "model_version": "test-model",
            "prompt_version": "prompt-v2",
            "score_formula_version": "evidence-v2",
            "result": {
                "memo": {"company_snapshot": "Signal Works builds climate software."},
                "adversarial_view": {"risks": ["Revenue claim not independently verified"]},
                "run_metadata": {"model_version": "test-model"},
            },
        },
        claims=[{
            "claim_id": "claim-1",
            "claim_text": "The team reports three pilots.",
            "source_kind": "retrieved_observation",
            "status": "supported",
            "confidence": 0.71,
            "evidence": [{
                "evidence_id": "evidence-1",
                "source_name": "Public case study",
                "source_url": "https://example.com/case-study",
                "supporting_excerpt": "Three pilot customers were named.",
                "observed_at": "2026-11-01T00:00:00+00:00",
            }],
        }],
        evidence=[{
            "evidence_id": "evidence-1",
            "source_name": "Public case study",
            "source_url": "https://example.com/case-study",
            "excerpt": "Three pilot customers were named.",
            "observed_at": "2026-11-01T00:00:00+00:00",
            "provenance": "retrieved_observation",
            "confidence": 0.85,
        }],
        decisions=[{
            "outcome": "continue_diligence",
            "rationale": "Confirm pilot conversion and expansion terms.",
            "decided_by": "user:partner@example.com",
            "decided_at": "2026-11-02T00:00:00+00:00",
        }],
        generated_at=datetime(2026, 11, 3, tzinfo=timezone.utc),
    )


def test_ic_markdown_package_keeps_model_evidence_and_human_decision_distinct():
    markdown = sample_package()

    assert "Evaluation: `eval-123`" in markdown
    assert "## Adversarial review" in markdown
    assert "## Claim ledger" in markdown
    assert "**supported**" in markdown
    assert "Three pilot customers were named." in markdown
    assert "## Recorded IC decisions" in markdown
    assert "Confirm pilot conversion and expansion terms." in markdown
    assert "not an investment recommendation" in markdown


def test_ic_pdf_is_a_bounded_pdf_document():
    pdf = build_ic_pdf(sample_package())

    assert pdf.startswith(b"%PDF-")
    assert b"%%EOF" in pdf[-32:]

from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from starlette.responses import Response

import api.v1 as v1
from api.worker import _record_from_work


def _request(role="member"):
    return SimpleNamespace(state=SimpleNamespace(
        identity=SimpleNamespace(organization_id="org-1", user_id="user-1"), role=role,
    ))


def test_signal_promotion_requires_explicit_external_processing_acknowledgement():
    with pytest.raises(ValidationError):
        v1.SignalPromotionRequest(company_name="Canonical Labs", external_processing_acknowledged=False)


def test_signal_promotion_requires_a_human_confirmed_canonical_company_name():
    with pytest.raises(ValidationError):
        v1.SignalPromotionRequest(company_name="   ", external_processing_acknowledged=True)


def test_promote_route_queues_human_entered_identity_and_source_reference(monkeypatch):
    seen = {}

    def create_evaluation(**kwargs):
        seen.update(kwargs)
        return {"company_id": "company-1", "evaluation_id": "evaluation-1", "job_id": "job-1", "replayed": False}

    monkeypatch.setattr(v1.jobs, "create_evaluation", create_evaluation)
    payload = v1.SignalPromotionRequest(
        company_name="  Canonical   Labs ", founder_name=None, context="A human note from the scout.",
        external_processing_acknowledged=True,
    )
    response = Response()

    result = v1.promote_sourcing_signal(
        "signal-1", payload, _request(), response, "promotion-key-001",
    )

    assert result["company_id"] == "company-1"
    assert seen["organization_id"] == "org-1"
    assert seen["user_id"] == "user-1"
    assert seen["idempotency_key"] == "promotion-key-001"
    request = seen["request"]
    assert request["company_name"] == "Canonical Labs"
    assert request["founder_name"] == "Founder not identified"
    assert request["deck_text"] == "A human note from the scout."
    assert request["source_signal_id"] == "signal-1"
    assert request["external_processing_acknowledged"] is True
    assert request["confirmed_distinct_company"] is False
    assert response.headers["Idempotency-Replayed"] == "false"


def test_promote_route_forwards_explicit_distinct_company_decision(monkeypatch):
    seen = {}
    monkeypatch.setattr(v1.jobs, "create_evaluation", lambda **kwargs: (
        seen.update(kwargs) or {"company_id": "company-new", "evaluation_id": "eval-1", "job_id": "job-1", "replayed": False}
    ))
    payload = v1.SignalPromotionRequest(
        company_name="Northstar Labs", external_processing_acknowledged=True,
        confirmed_distinct_company=True,
    )

    v1.promote_sourcing_signal("signal-1", payload, _request(), Response(), "promotion-key-distinct-1")

    assert seen["request"]["confirmed_distinct_company"] is True


def test_signal_promotion_cannot_claim_distinct_and_existing_company():
    with pytest.raises(ValidationError, match="distinct company decision"):
        v1.SignalPromotionRequest(
            company_name="Existing Labs", existing_company_id="company-1",
            external_processing_acknowledged=True, confirmed_distinct_company=True,
        )


def test_promote_route_can_attach_signal_to_a_human_selected_existing_company(monkeypatch):
    seen = {}
    monkeypatch.setattr(v1.jobs, "create_evaluation", lambda **kwargs: (
        seen.update(kwargs) or {"company_id": "company-existing", "evaluation_id": "evaluation-2", "job_id": "job-2", "replayed": False}
    ))
    payload = v1.SignalPromotionRequest(
        company_name="Existing Labs", context="Scout-verified launch update.",
        existing_company_id="company-existing", external_processing_acknowledged=True,
    )

    result = v1.promote_sourcing_signal("signal-1", payload, _request(), Response(), "promotion-key-002")

    assert result["company_id"] == "company-existing"
    assert seen["request"]["company_id"] == "company-existing"
    assert seen["request"]["intent"] == "reevaluate"
    assert seen["request"]["company_name"] == "Existing Labs"


def test_viewer_cannot_promote_an_accepted_signal(monkeypatch):
    monkeypatch.setattr(v1.jobs, "create_evaluation", lambda **_kwargs: pytest.fail("viewer must not enqueue diligence"))
    payload = v1.SignalPromotionRequest(company_name="Canonical Labs", external_processing_acknowledged=True)

    with pytest.raises(v1.HTTPException) as error:
        v1.promote_sourcing_signal("signal-1", payload, _request("viewer"), Response(), "promotion-key-001")

    assert error.value.status_code == 403


def test_promoted_signal_evidence_is_restored_for_evaluation_persistence():
    work = {
        "input": {
            "founder_name": "Founder not identified",
            "company_name": "Northstar",
            "deck_text": "",
            "source_evidence": [{
                "evidence_id": "evidence-1",
                "source": "public_registry",
                "title": "Northstar launch",
                "url": "https://example.com/northstar",
                "content": "Northstar launched its product.",
                "collected_at": "2026-01-01T00:00:00+00:00",
                "confidence": 0.0,
                "provenance": "retrieved_observation",
            }],
        },
        "stages": {},
    }

    record = _record_from_work(work)

    assert len(record.source_evidence) == 1
    assert record.source_evidence[0].evidence_id == "evidence-1"

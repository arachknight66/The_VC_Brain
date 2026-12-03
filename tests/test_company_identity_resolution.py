from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Response

import api.v1 as versioned_api
from api.jobs import (
    DuplicateCompanyError,
    _company_identity_lock_key,
    _primary_name_token,
)
from api.v1 import IntakeRequest


def _intake(**overrides) -> IntakeRequest:
    payload = {
        "founder_name": "Founder",
        "company_name": "Northstar Analytics",
        "deck_text": "Company context",
        "external_processing_acknowledged": True,
    }
    payload.update(overrides)
    return IntakeRequest(**payload)


def test_company_identity_decisions_are_explicit_and_bound_to_intent():
    assert _intake(confirmed_distinct_company=True).confirmed_distinct_company is True
    assert _intake(
        intent="new_deck_version", company_id="company-1", confirm_company_alias=True,
    ).confirm_company_alias is True

    with pytest.raises(ValueError, match="distinct-company decision"):
        _intake(intent="new_deck_version", company_id="company-1", confirmed_distinct_company=True)
    with pytest.raises(ValueError, match="only be confirmed for a selected deck version"):
        _intake(confirm_company_alias=True)


def test_company_name_candidate_guard_ignores_leading_articles_and_requires_brand_similarity():
    assert _primary_name_token("The Northstar Analytics") == "northstar"
    assert _primary_name_token("North Star Analytics") == "north"


def test_company_creation_and_alias_confirmation_use_one_tenant_name_lock_namespace():
    canonical_name_lock = _company_identity_lock_key("org-a", "northstar labs")
    alias_lock = _company_identity_lock_key("org-a", "northstar labs")
    other_tenant_lock = _company_identity_lock_key("org-b", "northstar labs")

    assert canonical_name_lock == alias_lock
    assert canonical_name_lock != other_tenant_lock


def test_intake_preserves_possible_match_details_in_conflict_response(monkeypatch):
    candidates = [{
        "company_id": "company-existing",
        "name": "Northstar Analytics Group",
        "match_type": "similar_name",
        "similarity": 0.7812,
    }]

    def reject_unreviewed_candidate(**kwargs):
        assert kwargs["request"]["confirmed_distinct_company"] is False
        raise DuplicateCompanyError(candidates, code="possible_company_matches")

    monkeypatch.setattr(versioned_api.jobs, "create_evaluation", reject_unreviewed_candidate)
    request = SimpleNamespace(state=SimpleNamespace(
        role="member",
        identity=SimpleNamespace(organization_id="org-1", user_id="member-1"),
    ))

    with pytest.raises(HTTPException) as error:
        versioned_api.submit_intake(
            _intake(), request, Response(), "identity-match-key-1",
        )

    assert error.value.status_code == 409
    assert error.value.detail == {
        "code": "possible_company_matches",
        "message": "A company with this name already exists in this organization",
        "candidates": candidates,
    }


def test_intake_forwards_confirmed_distinct_choice_to_service(monkeypatch):
    seen = {}

    def accept_distinct(**kwargs):
        seen.update(kwargs)
        return {"company_id": "company-new", "evaluation_id": "eval-1", "job_id": "job-1", "replayed": False}

    monkeypatch.setattr(versioned_api.jobs, "create_evaluation", accept_distinct)
    request = SimpleNamespace(state=SimpleNamespace(
        role="member",
        identity=SimpleNamespace(organization_id="org-1", user_id="member-1"),
    ))

    result = versioned_api.submit_intake(
        _intake(confirmed_distinct_company=True), request, Response(), "identity-match-key-2",
    )

    assert result["company_id"] == "company-new"
    assert seen["request"]["confirmed_distinct_company"] is True


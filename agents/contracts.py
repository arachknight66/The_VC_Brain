"""Validated response contracts shared by the LLM-backed agents."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr

PROMPT_VERSION = "vcbrain-prompt-set-v3"


class StrictResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ClaimExtractionResponse(StrictResponse):
    claims: list[StrictStr] = Field(max_length=6)


class DeckConflict(StrictResponse):
    topic: StrictStr = Field(min_length=1, max_length=200)
    first_quote: StrictStr = Field(min_length=1, max_length=600)
    second_quote: StrictStr = Field(min_length=1, max_length=600)


class DeckReadingResponse(StrictResponse):
    problem: list[StrictStr] = Field(max_length=6)
    product: list[StrictStr] = Field(max_length=6)
    market: list[StrictStr] = Field(max_length=6)
    competition: list[StrictStr] = Field(max_length=6)
    financials: list[StrictStr] = Field(max_length=6)
    conflicts: list[DeckConflict] = Field(max_length=5)


class TrustClassificationResponse(StrictResponse):
    evidence_category: Literal["known_verified", "statistical_association", "unverifiable"]
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    source: StrictStr | None
    supporting_excerpt: StrictStr | None
    contradiction_flag: StrictBool


class AxisAssessmentResponse(StrictResponse):
    score: float = Field(ge=0, le=100, allow_inf_nan=False)
    rating: Literal[
        "exceptional", "strong", "solid", "weak", "red_flag",
        "bullish", "neutral", "bear",
        "strong_fit", "plausible_fit", "weak_fit", "poor_fit",
    ]
    trend: Literal["improving", "stable", "declining"]
    rationale: StrictStr = Field(min_length=1, max_length=3000)


class FounderAxisAssessmentResponse(AxisAssessmentResponse):
    rating: Literal["exceptional", "strong", "solid", "weak", "red_flag"]


class MarketAxisAssessmentResponse(AxisAssessmentResponse):
    rating: Literal["bullish", "neutral", "bear"]


class IdeaAxisAssessmentResponse(AxisAssessmentResponse):
    rating: Literal["strong_fit", "plausible_fit", "weak_fit", "poor_fit"]


class AdversarialReviewResponse(StrictResponse):
    bear_case_summary: StrictStr = Field(min_length=1, max_length=3000)
    key_risks: list[StrictStr] = Field(max_length=20)
    unresolved_red_flags: list[StrictStr] = Field(max_length=20)
    what_would_change_my_mind: StrictStr = Field(min_length=1, max_length=2000)


class CompanySnapshotResponse(StrictResponse):
    company_snapshot: StrictStr = Field(min_length=1, max_length=2000)


class VisualPageObservation(StrictResponse):
    page_number: int = Field(ge=1, le=50)
    observation: StrictStr = Field(min_length=1, max_length=500)


class VisualPageObservationsResponse(StrictResponse):
    observations: list[VisualPageObservation] = Field(max_length=5)


class InvestorChatStep(StrictResponse):
    label: StrictStr = Field(min_length=1, max_length=120)
    content: StrictStr = Field(min_length=1, max_length=1200)


class InvestorChatResponse(StrictResponse):
    steps: list[InvestorChatStep] = Field(min_length=1, max_length=4)
    answer: StrictStr = Field(min_length=1, max_length=2500)
    cited_evidence_ids: list[StrictStr] = Field(max_length=20)


class NaturalLanguageFiltersResponse(StrictResponse):
    sector: StrictStr | None
    geography: StrictStr | None
    stage: StrictStr | None
    pipeline_stage: Literal[
        "sourcing", "review", "diligence", "ic_ready", "portfolio", "on_hold", "passed"
    ] | None
    keywords: list[StrictStr] = Field(max_length=10)

"""Pydantic request and response contracts for /api/v1 endpoints."""
from __future__ import annotations

import math
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    field_validator,
    model_validator,
)

from api.notifications import NotificationConfigurationError, validate_slack_webhook
from utils.safe_urls import safe_public_http_url


class SourcingScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=500)
    sources: list[str] = Field(min_length=1, max_length=8)
    max_results: int = Field(default=8, ge=1, le=50)
    persist: Literal[False] = False

class SourcingScanAccepted(BaseModel):
    job_id: str
    replayed: bool
    status: Literal["queued"]

class SourcingPreviewResult(BaseModel):
    preview_id: str
    signals: list[dict]
    errors: dict[str, str]
    usage: dict

class SemanticIndexRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entity_type: Literal["company", "evaluation"]
    evaluation_id: str | None = Field(default=None, min_length=1, max_length=200)
    external_processing_acknowledged: StrictBool

    @model_validator(mode="after")
    def validate_processing_and_entity(self):
        if not self.external_processing_acknowledged:
            raise ValueError("Acknowledge external embedding-provider processing before indexing")
        if self.entity_type == "evaluation" and not self.evaluation_id:
            raise ValueError("Choose the evaluation to index")
        if self.entity_type == "company" and self.evaluation_id:
            raise ValueError("An evaluation ID is only valid when indexing an evaluation")
        return self

class SemanticIndexAccepted(BaseModel):
    job_id: str
    replayed: bool
    status: Literal["queued"]

class SignalPromotionAccepted(BaseModel):
    company_id: str
    evaluation_id: str
    job_id: str
    replayed: bool

class SourcingReviewBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_id: str | None = Field(default=None, min_length=20, max_length=100)
    accepted_ids: list[str] = Field(max_length=100)
    dismissed_ids: list[str] = Field(max_length=100)

    @model_validator(mode="after")
    def disjoint_actions(self):
        if set(self.accepted_ids) & set(self.dismissed_ids):
            raise ValueError("A signal cannot be both accepted and dismissed")
        if self.preview_id is None and not (self.accepted_ids or self.dismissed_ids):
            raise ValueError("Stored signal review requires at least one signal ID")
        return self

class SignalPromotionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company_name: str = Field(min_length=1, max_length=200)
    existing_company_id: str | None = Field(default=None, max_length=200)
    founder_name: str | None = Field(default=None, max_length=160)
    context: str = Field(default="", max_length=5000)
    external_processing_acknowledged: StrictBool
    confirmed_distinct_company: StrictBool = False

    @field_validator("company_name")
    @classmethod
    def normalize_company_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Enter the company’s canonical name before promotion")
        return value

    @field_validator("founder_name")
    @classmethod
    def normalize_optional_founder(cls, value: str | None) -> str | None:
        normalized = " ".join(value.split()) if value else ""
        return normalized or None

    @model_validator(mode="after")
    def require_processing_acknowledgement(self):
        if not self.external_processing_acknowledged:
            raise ValueError("Acknowledge external AI/search provider processing before promoting")
        if self.confirmed_distinct_company and self.existing_company_id:
            raise ValueError("A distinct company decision cannot target an existing company")
        return self

class IntakeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    founder_name: str = Field(min_length=1, max_length=160)
    company_name: str = Field(min_length=1, max_length=200)
    deck_text: str = Field(min_length=1, max_length=1_000_000)
    sector: str | None = Field(default=None, max_length=120)
    stage: str | None = Field(default=None, max_length=80)
    geography: str | None = Field(default=None, max_length=120)
    external_processing_acknowledged: StrictBool
    intent: Literal["new_company", "new_deck_version", "reevaluate"] = "new_company"
    company_id: str | None = Field(default=None, max_length=200)
    confirmed_distinct_company: StrictBool = False
    confirm_company_alias: StrictBool = False

    @field_validator("founder_name", "company_name")
    @classmethod
    def names_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Value must not be blank")
        return value.strip()

    @field_validator("deck_text")
    @classmethod
    def deck_text_byte_limit(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 1_000_000:
            raise ValueError("Deck text exceeds the 1 MB intake limit")
        return value

    @model_validator(mode="after")
    def require_explicit_company_intent(self):
        if self.intent == "new_company" and self.company_id:
            raise ValueError("company_id is not valid for a new company")
        if self.intent != "new_company" and not self.company_id:
            raise ValueError("company_id is required for a new version or reevaluation")
        if self.confirmed_distinct_company and (self.intent != "new_company" or self.company_id):
            raise ValueError("A distinct-company decision is only valid for a new company")
        if self.confirm_company_alias and (self.intent != "new_deck_version" or not self.company_id):
            raise ValueError("A company alias can only be confirmed for a selected deck version")
        if not self.external_processing_acknowledged:
            raise ValueError("Acknowledge external AI/search provider processing before submitting")
        return self

class SignalReviewAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["accept", "dismiss"]
    note: str = Field(default="", max_length=1000)

class IntakeAccepted(BaseModel):
    company_id: str
    evaluation_id: str
    job_id: str
    replayed: bool

class InvitationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=5, max_length=320)
    role: Literal["member", "viewer"]

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", normalized):
            raise ValueError("A valid email address is required")
        return normalized

class InvitationAccept(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=30, max_length=200)

class MembershipRoleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["admin", "member", "viewer"]

class OrganizationBudgetUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    daily_limit_usd: Decimal = Field(ge=0, le=1_000_000)
    monthly_limit_usd: Decimal = Field(ge=0, le=10_000_000)
    spending_enabled: bool = False
    storage_limit_bytes: int = Field(default=0, ge=0, le=10_000_000_000_000)

    @model_validator(mode="after")
    def enabled_requires_limits(self):
        if self.spending_enabled and (self.daily_limit_usd <= 0 or self.monthly_limit_usd <= 0):
            raise ValueError("Both positive budget limits are required before spending is enabled")
        return self

class OrganizationDeletionConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmation: str = Field(min_length=1, max_length=200)

class SlackWebhookUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    webhook_url: str = Field(min_length=1, max_length=512)

    @field_validator("webhook_url")
    @classmethod
    def require_slack_webhook(cls, value: str) -> str:
        try:
            return validate_slack_webhook(value)
        except NotificationConfigurationError as exc:
            raise ValueError(str(exc)) from exc

class SavedSearchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    query: str = Field(max_length=240)
    filters: dict[str, str | int | float | bool] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def saved_search_name_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Saved search name must not be blank")
        return value.strip()

    @field_validator("filters")
    @classmethod
    def bound_saved_search_filters(cls, value: dict) -> dict:
        if len(value) > 12 or any(
            len(str(key)) > 80
            or len(str(item)) > 240
            or (isinstance(item, float) and not math.isfinite(item))
            for key, item in value.items()
        ):
            raise ValueError("Saved search filters are too large")
        return value

class DecisionScenarioWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    assumptions: dict[str, int | float | str | bool] = Field(min_length=1, max_length=12)
    company_ids: list[str] = Field(default_factory=list, max_length=4)
    expected_version: int | None = Field(default=None, ge=1)

    @field_validator("name")
    @classmethod
    def scenario_name_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Scenario name must not be blank")
        return value.strip()

    @field_validator("assumptions")
    @classmethod
    def validate_scenario_assumptions(cls, value: dict) -> dict:
        if any(len(str(key)) > 80 or len(str(item)) > 240 or
               (isinstance(item, float) and not math.isfinite(item)) for key, item in value.items()):
            raise ValueError("Scenario assumptions are too large")
        return value

    @field_validator("company_ids")
    @classmethod
    def unique_scenario_companies(cls, value: list[str]) -> list[str]:
        normalized = [item.strip() for item in value]
        if any(not item or len(item) > 200 for item in normalized) or len(set(normalized)) != len(normalized):
            raise ValueError("Scenario company IDs must be unique and non-blank")
        return normalized

class WatchlistCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company_id: str = Field(min_length=1, max_length=200)

class CompanyNoteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str = Field(min_length=1, max_length=10000)

    @field_validator("body")
    @classmethod
    def note_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A note cannot be blank")
        return value.strip()

class TrackedMetricCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    unit: str = Field(min_length=1, max_length=32)
    threshold_direction: Literal["above", "below"]
    threshold_value: Decimal = Field(gt=Decimal("-1e16"), lt=Decimal("1e16"))

    @field_validator("name", "unit")
    @classmethod
    def trim_metric_labels(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Metric name and unit cannot be blank")
        return cleaned

    @field_validator("threshold_value")
    @classmethod
    def finite_threshold(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value.as_tuple().exponent < -8:
            raise ValueError("Threshold must be finite with at most eight decimal places")
        return value

class MetricObservationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: Decimal = Field(gt=Decimal("-1e16"), lt=Decimal("1e16"))
    observed_on: date
    evidence_id: str = Field(min_length=1, max_length=200)
    supporting_excerpt: str = Field(min_length=1, max_length=4000)

    @field_validator("value")
    @classmethod
    def finite_observation(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value.as_tuple().exponent < -8:
            raise ValueError("Metric value must be finite with at most eight decimal places")
        return value

    @field_validator("supporting_excerpt")
    @classmethod
    def trim_observation_excerpt(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("A supporting evidence excerpt is required")
        return cleaned

class MetricObservationReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["accepted", "rejected"]
    note: str = Field(default="", max_length=1000)

class IcDecisionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: Literal["invest", "pass", "continue_diligence", "defer"]
    rationale: str = Field(min_length=1, max_length=10000)
    evaluation_id: str | None = Field(default=None, max_length=200)

    @field_validator("rationale")
    @classmethod
    def rationale_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A decision requires a rationale")
        return value.strip()

class CompanyRatingWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=0)
    score: int = Field(ge=1, le=5)
    rationale: str = Field(default="", max_length=3000)

    @field_validator("rationale")
    @classmethod
    def trim_rating_rationale(cls, value: str) -> str:
        return value.strip()

class CompanyStagePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    pipeline_stage: str | None = Field(default=None, max_length=100)

    @field_validator("pipeline_stage")
    @classmethod
    def normalize_company_stage(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None

    @model_validator(mode="after")
    def require_stage_field(self):
        if "pipeline_stage" not in self.model_fields_set:
            raise ValueError("A pipeline_stage value is required; use null to clear it")
        return self

class CompanyTaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    assigned_to: str | None = Field(default=None, min_length=1, max_length=200)
    due_at: datetime | None = None

    @field_validator("title")
    @classmethod
    def task_title_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A task title cannot be blank")
        return value.strip()

    @field_validator("due_at")
    @classmethod
    def due_at_requires_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("Task due dates must include a timezone")
        return value

class CompanyTaskPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    title: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    status: Literal["open", "in_progress", "blocked", "done"] | None = None
    assigned_to: str | None = Field(default=None, max_length=200)
    due_at: datetime | None = None

    @field_validator("title")
    @classmethod
    def patched_task_title_not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("A task title cannot be blank")
        return value.strip() if value is not None else value

    @field_validator("due_at")
    @classmethod
    def patched_due_at_requires_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("Task due dates must include a timezone")
        return value

    @model_validator(mode="after")
    def require_task_patch(self):
        changes = self.model_fields_set - {"expected_version"}
        if not changes:
            raise ValueError("At least one task field is required")
        if "title" in changes and self.title is None:
            raise ValueError("Task title cannot be null")
        if "description" in changes and self.description is None:
            raise ValueError("Task description cannot be null; use an empty string to clear it")
        if "status" in changes and self.status is None:
            raise ValueError("Task status cannot be null")
        return self


class OrganizationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)
    fund_type: Literal["solo", "fund", "cvc"] = "fund"
    thesis_summary: str = Field(default="", max_length=500)
    display_name: str | None = Field(default=None, max_length=120)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Organization name must be at least 2 characters")
        return cleaned

    @field_validator("thesis_summary")
    @classmethod
    def normalize_thesis(cls, value: str) -> str:
        return value.strip()


class OrganizationThesisUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    thesis_summary: str = Field(max_length=500)

    @field_validator("thesis_summary")
    @classmethod
    def normalize_thesis(cls, value: str) -> str:
        return value.strip()


class EmailRegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=5, max_length=320)
    password: str = Field(min_length=10, max_length=128)
    display_name: str = Field(min_length=1, max_length=120)
    return_to: str = Field(default="/", max_length=300)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", cleaned):
            raise ValueError("Enter a valid email address")
        return cleaned

    @field_validator("display_name")
    @classmethod
    def normalize_display_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Display name is required")
        return cleaned


class EmailLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=5, max_length=320)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", cleaned):
            raise ValueError("Enter a valid email address")
        return cleaned


class MagicLinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=5, max_length=320)
    return_to: str = Field(default="/", max_length=300)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", cleaned):
            raise ValueError("Enter a valid email address")
        return cleaned


class MagicLinkVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=16, max_length=256)


class RegistrationConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=16, max_length=256)
    binding: str | None = Field(default=None, max_length=256)


class OAuthResolveRequest(MagicLinkRequest):
    """A verified ID token's immutable subject, plus its unproven email claim."""

    provider: Literal["microsoft"]
    provider_subject: str = Field(min_length=8, max_length=200)
    display_name: str = Field(min_length=1, max_length=320)


class SubscriptionUpgradeRequestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requested_plan_code: Literal["pro", "team", "enterprise"]
    team_size_estimate: int | None = Field(default=None, ge=1, le=500)
    note: str = Field(default="", max_length=500)

    @field_validator("note")
    @classmethod
    def normalize_note(cls, value: str) -> str:
        return value.strip()


class CompanyChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=1500)
    external_processing_acknowledged: StrictBool

    @field_validator("question")
    @classmethod
    def normalize_question(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Question cannot be blank")
        return cleaned


class CheckoutSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_code: Literal["pro", "team"]


class SsoConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    protocol: Literal["oidc", "saml"] = "oidc"
    issuer_url: str = Field(min_length=8, max_length=500)
    client_id: str = Field(min_length=2, max_length=200)
    client_secret: str | None = Field(default=None, max_length=500)
    email_domains: list[str] = Field(default_factory=list, max_length=10)
    enabled: StrictBool = False

    @field_validator("issuer_url")
    @classmethod
    def validate_issuer(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned.startswith("https://"):
            raise ValueError("SSO issuer URL must use https://")
        return cleaned

    @field_validator("email_domains")
    @classmethod
    def normalize_domains(cls, domains: list[str]) -> list[str]:
        normalized: list[str] = []
        for domain in domains:
            cleaned = domain.strip().lower().lstrip("@")
            if cleaned and re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", cleaned):
                normalized.append(cleaned)
        return list(dict.fromkeys(normalized))


class MetricSuggestionReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["accepted", "dismissed"]

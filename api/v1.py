"""Versioned tenant-scoped API aggregator (/api/v1).

Individual route groups live under ``api/routers/`` and Pydantic contracts live
in ``api/schemas/v1.py``. This module mounts all domain routers onto ``router``
and re-exports schemas, handlers, and runtime collaborators for backward
compatibility.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from api import semantic_search
from api.deps import (
    _decode_cursor,
    _excerpt_contains_numeric_value,
    _identity,
    _load_task,
    _lock_organization,
    _prevent_last_admin_loss,
    _require_admin,
    _require_writer,
    _role,
    _validate_task_assignee,
    jobs,
    list_user_organizations,
    organization_operations_overview,
    run_in_threadpool,
    tenant_connection,
)
from api.private_storage import SupabasePrivateStorage
from api.schemas.v1 import (
    SourcingScanRequest,
    SourcingScanAccepted,
    SourcingPreviewResult,
    SemanticIndexRequest,
    SemanticIndexAccepted,
    SignalPromotionAccepted,
    SourcingReviewBatch,
    SignalPromotionRequest,
    IntakeRequest,
    SignalReviewAction,
    IntakeAccepted,
    InvitationCreate,
    InvitationAccept,
    MembershipRoleUpdate,
    OrganizationBudgetUpdate,
    OrganizationDeletionConfirmation,
    SlackWebhookUpdate,
    SavedSearchCreate,
    DecisionScenarioWrite,
    WatchlistCreate,
    CompanyNoteCreate,
    TrackedMetricCreate,
    MetricObservationCreate,
    MetricObservationReview,
    IcDecisionCreate,
    CompanyRatingWrite,
    CompanyStagePatch,
    CompanyTaskCreate,
    CompanyTaskPatch,
    OrganizationCreate,
    EmailRegisterRequest,
    EmailLoginRequest,
    MagicLinkRequest,
    MagicLinkVerifyRequest,
    OAuthResolveRequest,
    RegistrationConfirmRequest,
    SubscriptionUpgradeRequestCreate,
    CompanyChatRequest,
    CheckoutSessionRequest,
    SsoConfigUpdate,
    MetricSuggestionReview,
)
from api.routers.enterprise import (
    get_sso_integration,
    upsert_sso_integration,
    delete_sso_integration,
    list_metric_suggestions,
    extract_metric_suggestions,
    review_metric_suggestion,
    router as enterprise_router,
)
from api.routers.ai_assistant import (
    natural_language_search_companies,
    list_company_chat_messages,
    post_company_chat_message,
    router as ai_assistant_router,
)
from api.routers.subscriptions import (
    get_organization_subscription,
    create_subscription_upgrade_request,
    start_subscription_checkout,
    start_subscription_portal,
    stripe_webhook,
    router as subscriptions_router,
)
from api.routers.auth import (
    register_email_account,
    confirm_registration,
    resolve_oauth_identity,
    login_email_account,
    request_magic_link,
    verify_magic_link,
    router as auth_router,
)
from api.routers.organizations import (
    get_organization_context,
    create_organization,
    get_organization_lifecycle,
    request_organization_deletion,
    restore_organization,
    get_current_context,
    list_organization_members,
    list_organization_invitations,
    revoke_organization_invitation,
    update_organization_member,
    remove_organization_member,
    create_invitation,
    accept_invitation,
    router as organizations_router,
)
from api.routers.sourcing import (
    run_sourcing_scan,
    get_sourcing_preview,
    list_sourcing_signals,
    review_sourcing_signals,
    promote_sourcing_signal,
    router as sourcing_router,
)
from api.routers.intake import (
    submit_intake,
    submit_artifact_intake,
    get_artifact_pages,
    get_artifact_download,
    router as intake_router,
)
from api.routers.jobs import (
    get_job_status,
    list_recent_jobs,
    get_job_events,
    cancel_job,
    retry_job,
    router as jobs_router,
)
from api.routers.operations import (
    enqueue_organization_export,
    get_organization_export_status,
    get_organization_budget,
    get_operations_overview,
    update_organization_budget,
    get_slack_integration,
    set_slack_integration,
    delete_slack_integration,
    list_notifications,
    retry_notification,
    router as operations_router,
)
from api.routers.companies import (
    search_companies,
    semantic_search_companies,
    enqueue_semantic_index,
    get_company,
    update_company_stage,
    router as companies_router,
)
from api.routers.monitoring import (
    list_saved_searches,
    create_saved_search,
    delete_saved_search,
    list_watchlist,
    add_watchlist_company,
    remove_watchlist_company,
    list_company_tracked_metrics,
    create_company_tracked_metric,
    submit_metric_observation,
    review_metric_observation,
    router as monitoring_router,
)
from api.routers.diligence import (
    create_company_note,
    create_ic_decision,
    write_company_rating,
    create_company_task,
    update_company_task,
    router as diligence_router,
)
from api.routers.scenarios import (
    list_decision_scenarios,
    create_decision_scenario,
    update_decision_scenario,
    delete_decision_scenario,
    export_ic_package,
    router as scenarios_router,
)

router = APIRouter(prefix="/api/v1", tags=["v1"])
router.include_router(auth_router)
router.include_router(organizations_router)
router.include_router(sourcing_router)
router.include_router(intake_router)
router.include_router(jobs_router)
router.include_router(operations_router)
router.include_router(ai_assistant_router)
router.include_router(companies_router)
router.include_router(monitoring_router)
router.include_router(diligence_router)
router.include_router(scenarios_router)
router.include_router(subscriptions_router)
router.include_router(enterprise_router)

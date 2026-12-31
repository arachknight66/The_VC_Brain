#!/usr/bin/env python3
"""Small real-PostgreSQL isolation smoke used by CI and local operators."""
from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import quote, unquote, urlsplit

import psycopg
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api import sourcing_worker
from api.database import current_membership, list_user_organizations, tenant_connection
from api.jobs import (
    ArtifactStorageQuotaExceeded,
    DuplicateCompanyError,
    JobNotFoundError,
    PostgresJobRepository,
    StaleLeaseError,
)
from api.memo_revisions import (
    MemoRevisionWrite,
    create_memo_revision,
    list_memo_revisions,
)
from api.organization_export_worker import process_organization_export
from api.private_storage import SupabasePrivateStorage
from api.v1 import (
    CompanyNoteCreate,
    CompanyRatingWrite,
    CompanyStagePatch,
    CompanyTaskCreate,
    CompanyTaskPatch,
    IcDecisionCreate,
    InvitationAccept,
    InvitationCreate,
    MembershipRoleUpdate,
    OrganizationBudgetUpdate,
    SavedSearchCreate,
    DecisionScenarioWrite,
    SignalPromotionRequest,
    SourcingReviewBatch,
    WatchlistCreate,
    accept_invitation,
    add_watchlist_company,
    create_company_note,
    create_company_task,
    create_ic_decision,
    create_invitation,
    create_saved_search,
    create_decision_scenario,
    delete_decision_scenario,
    delete_saved_search,
    export_ic_package,
    get_artifact_download,
    get_artifact_pages,
    get_company,
    get_current_context,
    get_organization_context,
    get_job_events,
    get_job_status,
    get_operations_overview,
    get_organization_budget,
    get_organization_export_status,
    get_slack_integration,
    get_sourcing_preview,
    list_notifications,
    list_organization_members,
    list_organization_invitations,
    list_recent_jobs,
    list_saved_searches,
    list_decision_scenarios,
    update_decision_scenario,
    list_sourcing_signals,
    list_watchlist,
    promote_sourcing_signal,
    remove_watchlist_company,
    remove_organization_member,
    revoke_organization_invitation,
    review_sourcing_signals,
    search_companies,
    semantic_search_companies,
    update_company_stage,
    update_company_task,
    update_organization_member,
    update_organization_budget,
    write_company_rating,
)

TENANT_TABLES = {
    "vc_organizations", "vc_users", "vc_memberships", "vc_workspace_states",
    "vc_audit_events", "vc_invitations", "vc_companies", "vc_people",
    "vc_company_people", "vc_evaluations", "vc_evidence", "vc_claims",
    "vc_claim_evidence", "vc_artifacts", "vc_artifact_pages", "vc_jobs", "vc_job_stages",
    "vc_job_events", "vc_usage_reservations", "vc_organization_budgets",
    "vc_saved_searches", "vc_watchlists", "vc_notification_outbox",
    "vc_company_notes", "vc_ic_decisions", "vc_company_tasks",
    "vc_company_ratings", "vc_watchlist_observations", "vc_slack_integrations",
    "vc_signals", "vc_signal_previews", "vc_import_mappings", "vc_storage_reservations",
    "vc_memo_revisions", "vc_organization_exports", "vc_search_embeddings", "vc_company_aliases",
    "vc_decision_scenarios", "vc_semantic_embedding_reservations",
    "vc_tracked_metrics", "vc_metric_observations",
    "vc_organization_subscriptions", "vc_subscription_upgrade_requests",
    "vc_company_chat_messages", "vc_organization_sso_configs",
    "vc_metric_extraction_suggestions",
}

# Reachable only through SECURITY DEFINER functions; the runtime role has no grants.
PROTECTED_TABLES = {
    "vc_user_credentials", "vc_user_oauth_identities", "vc_auth_email_tokens",
    "vc_billing_webhook_events",
}

ORG_SCOPED_TABLES = TENANT_TABLES - {
    "vc_organizations", "vc_users", "vc_memberships", "vc_semantic_embedding_reservations",
}
SEED_PRIVATE_BYTES = b"Synthetic private artifact used by the PostgreSQL export smoke."


class InMemoryStorageResponse:
    def __init__(self, *, payload=None, content: bytes = b"", status_code: int = 200):
        self._payload = payload
        self.content = content
        self.status_code = status_code
        self.headers = {"content-length": str(len(content))}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"fake storage returned HTTP {self.status_code}")

    def json(self):
        return self._payload

    def iter_content(self, size: int):
        for offset in range(0, len(self.content), size):
            yield self.content[offset:offset + size]


class InMemoryPrivateStorageSession:
    """Small HTTP-shaped storage double exercising the real Supabase adapter."""

    def __init__(self, objects: dict[str, bytes]):
        self.objects = dict(objects)
        self.deleted: list[str] = []

    @staticmethod
    def _key(url: str, marker: str) -> str:
        path = urlsplit(url).path
        if marker not in path:
            raise AssertionError(f"Unexpected fake-storage path: {path}")
        return unquote(path.split(marker, 1)[1])

    def get(self, url: str, **_kwargs):
        path = urlsplit(url).path
        if path == "/storage/v1/bucket/vc-private":
            return InMemoryStorageResponse(payload={"public": False})
        key = self._key(url, "/storage/v1/object/vc-private/")
        if key not in self.objects:
            return InMemoryStorageResponse(status_code=404)
        return InMemoryStorageResponse(content=self.objects[key])

    def post(self, url: str, *, data=None, **_kwargs):
        path = urlsplit(url).path
        if "/storage/v1/object/sign/vc-private/" in path:
            key = self._key(url, "/storage/v1/object/sign/vc-private/")
            signed = f"/storage/v1/object/sign/vc-private/{quote(key, safe='/')}?token=smoke"
            return InMemoryStorageResponse(payload={"signedURL": signed})
        key = self._key(url, "/storage/v1/object/vc-private/")
        self.objects[key] = bytes(data or b"")
        return InMemoryStorageResponse(payload={"Key": key})

    def delete(self, url: str, **_kwargs):
        key = self._key(url, "/storage/v1/object/vc-private/")
        self.deleted.append(key)
        if key not in self.objects:
            return InMemoryStorageResponse(status_code=404)
        del self.objects[key]
        return InMemoryStorageResponse()


def seed_tenant(owner, suffix: str) -> None:
    """Create one linked row in every organization-scoped product table."""
    org = f"smoke-org-{suffix}"
    user = f"smoke-user-{suffix}"
    company = f"smoke-company-{suffix}"
    evaluation = f"smoke-evaluation-{suffix}"
    job = f"smoke-job-{suffix}"
    person = f"smoke-person-{suffix}"
    claim = f"smoke-claim-{suffix}"
    evidence = f"smoke-evidence-{suffix}"
    watchlist = f"smoke-watchlist-{suffix}"

    owner.execute(
        "INSERT INTO vc_workspace_states(organization_id,state_json,updated_by) VALUES (%s,'{}',%s)",
        (org, user),
    )
    owner.execute(
        "INSERT INTO vc_audit_events(id,organization_id,actor_user_id,action) VALUES (%s,%s,%s,'smoke')",
        (f"smoke-audit-{suffix}", org, user),
    )
    owner.execute(
        """INSERT INTO vc_company_aliases(id,organization_id,company_id,alias,normalized_alias,created_by)
           VALUES (%s,%s,%s,%s,%s,%s)""",
        (f"smoke-company-alias-{suffix}", org, company,
         f"Smoke Alias {suffix}", f"smoke alias {suffix}", user),
    )
    owner.execute(
        """INSERT INTO vc_invitations(id,organization_id,invited_email,role,token_hash,invited_by,expires_at)
           VALUES (%s,%s,%s,'member',%s,%s,now()+interval '1 day')""",
        (f"smoke-invitation-{suffix}", org, f"invite-{suffix}@example.invalid", f"token-{suffix}", user),
    )
    owner.execute(
        "INSERT INTO vc_people(id,organization_id,full_name) VALUES (%s,%s,%s)",
        (person, org, f"Person {suffix}"),
    )
    owner.execute(
        """INSERT INTO vc_company_people(id,organization_id,company_id,person_id,relationship)
           VALUES (%s,%s,%s,%s,'founder')""",
        (f"smoke-company-person-{suffix}", org, company, person),
    )
    owner.execute(
        """INSERT INTO vc_evaluations(id,organization_id,company_id,run_number,input_json,created_by)
           VALUES (%s,%s,%s,1,'{}',%s)""",
        (evaluation, org, company, user),
    )
    owner.execute(
        """INSERT INTO vc_search_embeddings
             (organization_id,entity_type,entity_id,company_id,summary,embedding,model)
           VALUES (%s,'company',%s,%s,'Smoke tenant search summary',array_fill(0::real, ARRAY[1536])::vector,'smoke')""",
        (org, company, company),
    )
    owner.execute(
        """INSERT INTO vc_memo_revisions(id,organization_id,evaluation_id,version,content,author_user_id)
           VALUES (%s,%s,%s,1,'{}',%s)""",
        (f"smoke-memo-revision-{suffix}", org, evaluation, user),
    )
    owner.execute(
        """INSERT INTO vc_evidence(id,organization_id,evaluation_id,source_category,source_name,excerpt,provenance)
           VALUES (%s,%s,%s,'smoke','fixture','evidence excerpt','retrieved_observation')""",
        (evidence, org, evaluation),
    )
    owner.execute(
        """INSERT INTO vc_organization_subscriptions(
             organization_id,plan_code,seat_limit,monthly_ai_cap_usd,daily_ai_cap_usd,storage_cap_bytes)
           VALUES (%s,'free',1,2,1,26214400)""",
        (org,),
    )
    owner.execute(
        """INSERT INTO vc_subscription_upgrade_requests(
             id,organization_id,current_plan_code,requested_plan_code,requested_by)
           VALUES (%s,%s,'free','team',%s)""",
        (f"smoke-upgrade-{suffix}", org, user),
    )
    owner.execute(
        """INSERT INTO vc_company_chat_messages(id,organization_id,company_id,role,author_user_id,content)
           VALUES (%s,%s,%s,'user',%s,'Private question')""",
        (f"smoke-chat-{suffix}", org, company, user),
    )
    owner.execute(
        """INSERT INTO vc_organization_sso_configs(organization_id,protocol,issuer_url,client_id,updated_by)
           VALUES (%s,'oidc','https://idp.example.invalid','client',%s)""",
        (org, user),
    )
    owner.execute(
        """INSERT INTO vc_metric_extraction_suggestions(
             id,organization_id,company_id,evidence_id,metric_name,unit,extracted_value,supporting_excerpt,created_by)
           VALUES (%s,%s,%s,%s,'ARR','USD',1,'evidence excerpt',%s)""",
        (f"smoke-suggestion-{suffix}", org, company, evidence, user),
    )
    metric = f"smoke-metric-{suffix}"
    owner.execute(
        """INSERT INTO vc_tracked_metrics
             (id,organization_id,company_id,name,unit,threshold_direction,threshold_value,created_by)
           VALUES (%s,%s,%s,'Smoke active users','users','above',100,%s)""",
        (metric, org, company, user),
    )
    owner.execute(
        """INSERT INTO vc_metric_observations
             (id,organization_id,metric_id,company_id,value,observed_on,evidence_id,supporting_excerpt,
              submitted_by,idempotency_key,request_fingerprint)
           VALUES (%s,%s,%s,%s,90,current_date,%s,'evidence excerpt',%s,%s,'smoke-fingerprint')""",
        (f"smoke-metric-observation-{suffix}", org, metric, company, evidence, user,
         f"metric-observation-{suffix}"),
    )
    owner.execute(
        """INSERT INTO vc_claims(id,organization_id,evaluation_id,claim_text,source_kind,status)
           VALUES (%s,%s,%s,'claim','retrieved_observation','supported')""",
        (claim, org, evaluation),
    )
    owner.execute(
        """INSERT INTO vc_claim_evidence(organization_id,claim_id,evidence_id,supporting_excerpt)
           VALUES (%s,%s,%s,'evidence excerpt')""",
        (org, claim, evidence),
    )
    owner.execute(
        """INSERT INTO vc_artifacts(id,organization_id,evaluation_id,artifact_type,object_key,original_filename,
                                    content_type,byte_size,sha256)
           VALUES (%s,%s,%s,'pitch_deck',%s,%s,'application/pdf',%s,%s)""",
        (f"smoke-artifact-{suffix}", org, evaluation, f"smoke/private-artifact-{suffix}.pdf", "smoke-deck.pdf",
         len(SEED_PRIVATE_BYTES), hashlib.sha256(SEED_PRIVATE_BYTES).hexdigest()),
    )
    owner.execute(
        """INSERT INTO vc_artifact_pages(id,organization_id,artifact_id,page_number,extracted_text)
           VALUES (%s,%s,%s,1,'page text')""",
        (f"smoke-artifact-page-{suffix}", org, f"smoke-artifact-{suffix}"),
    )
    owner.execute(
        """INSERT INTO vc_jobs(id,organization_id,job_type,status,created_by)
           VALUES (%s,%s,%s,'queued',%s)""",
        (job, org, "sourcing_preview" if suffix == "b" else "smoke", user),
    )
    owner.execute(
        """INSERT INTO vc_job_stages(id,organization_id,job_id,stage_key,status)
           VALUES (%s,%s,%s,'smoke','queued')""",
        (f"smoke-stage-{suffix}", org, job),
    )
    owner.execute(
        "INSERT INTO vc_job_events(organization_id,job_id,event_type) VALUES (%s,%s,'smoke')",
        (org, job),
    )
    owner.execute(
        "INSERT INTO vc_organization_exports(id,organization_id,job_id,created_by) VALUES (%s,%s,%s,%s)",
        (f"smoke-export-{suffix}", org, job, user),
    )
    owner.execute(
        """INSERT INTO vc_usage_reservations(id,organization_id,job_id,provider,estimated_usd)
           VALUES (%s,%s,%s,'smoke',0)""",
        (f"smoke-usage-{suffix}", org, job),
    )
    owner.execute("INSERT INTO vc_organization_budgets(organization_id,storage_limit_bytes) VALUES (%s,1048576)", (org,))
    owner.execute(
        """INSERT INTO vc_storage_reservations
             (organization_id,idempotency_key,fingerprint,byte_size,status,created_by)
           VALUES (%s,%s,'smoke-fingerprint',1,'cancelled',%s)""",
        (org, f"smoke-reservation-{suffix}", user),
    )
    owner.execute(
        """INSERT INTO vc_saved_searches(id,organization_id,name,query,created_by)
           VALUES (%s,%s,'Smoke','',%s)""",
        (f"smoke-search-{suffix}", org, user),
    )
    owner.execute(
        """INSERT INTO vc_decision_scenarios
             (id,organization_id,name,assumptions,company_ids,created_by,updated_by)
           VALUES (%s,%s,'Smoke scenario','{"team_conviction":60,"evidence_linkage":40}'::jsonb,%s::jsonb,%s,%s)""",
        (f"smoke-scenario-{suffix}", org, json.dumps([company]), user, user),
    )
    owner.execute(
        """INSERT INTO vc_watchlists(id,organization_id,company_id,added_by)
           VALUES (%s,%s,%s,%s)""",
        (watchlist, org, company, user),
    )
    owner.execute(
        """INSERT INTO vc_notification_outbox(id,organization_id,provider,event_type)
           VALUES (%s,%s,'smoke','smoke')""",
        (f"smoke-outbox-{suffix}", org),
    )
    owner.execute(
        """INSERT INTO vc_company_notes(id,organization_id,company_id,created_by,idempotency_key,request_fingerprint,body)
           VALUES (%s,%s,%s,%s,%s,'fingerprint','note')""",
        (f"smoke-note-{suffix}", org, company, user, f"note-{suffix}"),
    )
    owner.execute(
        """INSERT INTO vc_ic_decisions(id,organization_id,company_id,outcome,rationale,decided_by,idempotency_key,request_fingerprint)
           VALUES (%s,%s,%s,'defer','smoke decision',%s,%s,'fingerprint')""",
        (f"smoke-decision-{suffix}", org, company, user, f"decision-{suffix}"),
    )
    owner.execute(
        """INSERT INTO vc_company_tasks(id,organization_id,company_id,title,created_by,updated_by,idempotency_key,request_fingerprint)
           VALUES (%s,%s,%s,'Smoke task',%s,%s,%s,'fingerprint')""",
        (f"smoke-task-{suffix}", org, company, user, user, f"task-{suffix}"),
    )
    owner.execute(
        """INSERT INTO vc_company_ratings(id,organization_id,company_id,rater_user_id,score)
           VALUES (%s,%s,%s,%s,3)""",
        (f"smoke-rating-{suffix}", org, company, user),
    )
    owner.execute(
        """INSERT INTO vc_watchlist_observations(id,organization_id,watchlist_id,company_id,job_id,status)
           VALUES (%s,%s,%s,%s,%s,'empty')""",
        (f"smoke-observation-{suffix}", org, watchlist, company, job),
    )
    owner.execute(
        """INSERT INTO vc_slack_integrations(organization_id,encrypted_webhook,configured_by)
           VALUES (%s,'encrypted-smoke-secret',%s)""",
        (org, user),
    )
    owner.execute(
        """INSERT INTO vc_signals(id,organization_id,source,external_id,title,source_url,summary)
           VALUES (%s,%s,'smoke',%s,'Smoke source signal','https://example.com/smoke-signal',
                   'A public observation retained as diligence evidence.')""",
        (f"smoke-signal-{suffix}", org, f"signal-{suffix}"),
    )
    owner.execute(
        """INSERT INTO vc_signal_previews(organization_id,preview_id,actor_user_id,signals,expires_at,job_id)
           VALUES (%s,%s,%s,'[]'::jsonb,now()+interval '1 hour',%s)""",
        (org, f"smoke-preview-record-{suffix}", user, job),
    )
    owner.execute(
        """INSERT INTO vc_import_mappings(organization_id,source_key,source_table,source_id,
                                          target_table,target_id,source_fingerprint)
           VALUES (%s,'smoke','founders','legacy-id','vc_people',%s,'fingerprint')""",
        (org, person),
    )


def main() -> None:
    os.environ.setdefault("VC_BRAIN_STORAGE_MAX_BYTES", str(10 * 1024 * 1024))
    owner_url = os.getenv("VC_BRAIN_MIGRATION_DATABASE_URL", "").strip()
    runtime_url = os.getenv("VC_BRAIN_DATABASE_URL", "").strip()
    if not owner_url or not runtime_url:
        raise SystemExit("Set migration-owner and runtime URLs before running the PostgreSQL smoke")

    with psycopg.connect(owner_url) as owner:
        missing_rls = owner.execute(
            """SELECT tablename FROM pg_tables
               WHERE schemaname = 'public' AND tablename LIKE 'vc_%'
                 AND tablename NOT IN ('vc_schema_migrations', 'vc_platform_budget',
                                       'vc_platform_usage_reservations',
                                       'vc_subscription_plans')
               EXCEPT
               SELECT relname FROM pg_class
               WHERE relnamespace = 'public'::regnamespace
                 AND relrowsecurity AND relforcerowsecurity"""
        ).fetchall()
        if missing_rls:
            raise AssertionError(f"Tenant tables missing forced RLS: {missing_rls}")
        actual_tenant_tables = {
            row[0] for row in owner.execute(
                """SELECT tablename FROM pg_tables WHERE schemaname='public'
                   AND tablename LIKE 'vc_%' AND tablename NOT IN
                     ('vc_schema_migrations','vc_platform_budget','vc_platform_usage_reservations',
                      'vc_subscription_plans')"""
            ).fetchall()
        }
        reviewed_tables = TENANT_TABLES | PROTECTED_TABLES
        if actual_tenant_tables != reviewed_tables:
            raise AssertionError(
                f"Tenant table inventory changed: missing={sorted(reviewed_tables - actual_tenant_tables)}, "
                f"unreviewed={sorted(actual_tenant_tables - reviewed_tables)}"
            )
        for table in sorted(PROTECTED_TABLES):
            if owner.execute(
                "SELECT has_table_privilege('vc_runtime', %s, 'SELECT,INSERT,UPDATE,DELETE')", (table,)
            ).fetchone()[0]:
                raise AssertionError(f"Runtime role has direct access to protected table {table}")
        # The smoke adds more people than the shared five seats. Seat limits have their own tests.
        seat_limit = owner.execute("SELECT seat_limit FROM vc_subscription_plans WHERE code='free'").fetchone()[0]
        owner.execute("UPDATE vc_subscription_plans SET seat_limit=50 WHERE code='free'")
        owner.execute("""INSERT INTO vc_organizations(id,name) VALUES
                         ('smoke-org-a','Smoke A'), ('smoke-org-b','Smoke B'),
                         ('smoke-org-c','Smoke C'), ('smoke-org-d','Smoke D')""")
        owner.execute("""INSERT INTO vc_users(id,email,display_name) VALUES
                         ('smoke-user-a','smoke-a@example.invalid','Smoke A'),
                         ('smoke-user-b','smoke-b@example.invalid','Smoke B'),
                         ('smoke-user-c','smoke-c@example.invalid','Smoke C')""")
        owner.execute("""INSERT INTO vc_memberships(id,organization_id,user_id,role) VALUES
                         ('smoke-member-a','smoke-org-a','smoke-user-a','admin'),
                         ('smoke-member-b','smoke-org-b','smoke-user-b','admin'),
                         ('smoke-member-c1','smoke-org-c','smoke-user-c','admin'),
                         ('smoke-member-c2','smoke-org-d','smoke-user-c','viewer')""")
        owner.execute("""INSERT INTO vc_companies(id,organization_id,name,normalized_name,created_by) VALUES
                         ('smoke-company-a','smoke-org-a','Acme A','acme-a','smoke-user-a'),
                         ('smoke-company-b','smoke-org-b','Acme B','acme-b','smoke-user-b')""")
        seed_tenant(owner, "a")
        seed_tenant(owner, "b")
        owner.execute(
            "UPDATE vc_artifacts SET byte_size=999 WHERE organization_id=%s AND id=%s",
            ("smoke-org-b", "smoke-artifact-b"),
        )

    # Organization selection runs without trusting a caller-selected tenant:
    # membership RLS exposes only this user's active memberships, then each
    # organization row is read under its own transaction-local tenant context.
    context_identity = SimpleNamespace(user_id="smoke-user-c", email="smoke-c@example.invalid")
    available = list_user_organizations(context_identity)
    if {(item["id"], item["role"]) for item in available} != {
        ("smoke-org-c", "admin"), ("smoke-org-d", "viewer"),
    }:
        raise AssertionError(f"Organization context leaked or lost a membership: {available}")
    context_request = SimpleNamespace(state=SimpleNamespace(identity=context_identity))
    try:
        get_organization_context(context_request, None)
    except HTTPException as exc:
        if exc.status_code != 409 or exc.detail.get("error") != "organization_required":
            raise AssertionError(f"Multiple memberships did not require selection: {exc.status_code} {exc.detail}") from exc
    else:
        raise AssertionError("Multiple organization memberships did not require an explicit selection")
    selected_context = get_organization_context(context_request, "smoke-org-d")
    if selected_context["organization"]["id"] != "smoke-org-d" or selected_context["role"] != "viewer":
        raise AssertionError(f"Organization selection did not use the stored membership role: {selected_context}")
    try:
        get_organization_context(context_request, "smoke-org-b")
    except HTTPException as exc:
        if exc.status_code != 403:
            raise AssertionError(f"Foreign organization selection returned {exc.status_code}") from exc
    else:
        raise AssertionError("A foreign organization ID was accepted during selection")

    with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
        visible = runtime.execute(
            "SELECT id FROM vc_companies ORDER BY id"
        ).fetchall()
        if visible != [("smoke-company-a",)]:
            raise AssertionError(f"Tenant A observed unexpected companies: {visible}")
        members = runtime.execute(
            "SELECT user_id FROM vc_memberships ORDER BY user_id"
        ).fetchall()
        if members != [("smoke-user-a",)]:
            raise AssertionError(f"Tenant A observed unexpected memberships: {members}")
        organizations = runtime.execute("SELECT id FROM vc_organizations ORDER BY id").fetchall()
        if organizations != [("smoke-org-a",)]:
            raise AssertionError(f"Tenant A observed unexpected organizations: {organizations}")
        users = runtime.execute("SELECT id FROM vc_users ORDER BY id").fetchall()
        if users != [("smoke-user-a",)]:
            raise AssertionError(f"Tenant A observed unexpected users: {users}")
        for table in sorted(ORG_SCOPED_TABLES):
            visible_count = runtime.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            if visible_count != 1:
                raise AssertionError(
                    f"Tenant A expected one row in {table}, observed {visible_count}; "
                    "RLS may be missing or too broad"
                )
        runtime.execute(
            """UPDATE vc_metric_observations
               SET review_status='accepted', reviewed_by='smoke-user-a', reviewed_at=now()
               WHERE organization_id='smoke-org-a' AND id='smoke-metric-observation-a'"""
        )
        try:
            with runtime.transaction():
                runtime.execute(
                    """UPDATE vc_metric_observations SET value=91
                       WHERE organization_id='smoke-org-a' AND id='smoke-metric-observation-a'"""
                )
        except psycopg.errors.InsufficientPrivilege:
            pass
        else:
            raise AssertionError("Runtime role could rewrite an accepted metric observation")

    with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
        runtime.execute(
            """INSERT INTO vc_metric_observations
                 (id,organization_id,metric_id,company_id,value,observed_on,evidence_id,supporting_excerpt,
                  submitted_by,idempotency_key,request_fingerprint)
               VALUES ('smoke-metric-observation-crossing','smoke-org-a','smoke-metric-a','smoke-company-a',
                       110,current_date+1,'smoke-evidence-a','evidence excerpt','smoke-user-a',
                       'metric-crossing-a','smoke-crossing-fingerprint')"""
        )
        try:
            with runtime.transaction():
                runtime.execute(
                    """UPDATE vc_metric_observations
                       SET review_status='accepted', reviewed_by='smoke-user-a', reviewed_at=now()
                       WHERE organization_id='smoke-org-a' AND id='smoke-metric-observation-crossing'"""
                )
        except psycopg.errors.CheckViolation:
            pass
        else:
            raise AssertionError("Database accepted a metric review with an incorrect threshold crossing")
        runtime.execute(
            """UPDATE vc_metric_observations
               SET review_status='accepted', reviewed_by='smoke-user-a', reviewed_at=now(),
                   threshold_crossed=true, previous_value=90
               WHERE organization_id='smoke-org-a' AND id='smoke-metric-observation-crossing'"""
        )

    def memo_request(org: str, user: str, role: str, email: str | None = None):
        return SimpleNamespace(
            state=SimpleNamespace(
                identity=SimpleNamespace(
                    organization_id=org, user_id=user, email=email or f"{user}@example.invalid", role=role,
                ),
                role=role,
            )
        )

    operations_a = get_operations_overview(memo_request("smoke-org-a", "smoke-user-a", "admin"))
    operations_b = get_operations_overview(memo_request("smoke-org-b", "smoke-user-b", "admin"))
    if operations_a["queue"]["queued"] != 1 or operations_a["storage"]["used_bytes"] != len(SEED_PRIVATE_BYTES):
        raise AssertionError(f"Admin operations snapshot returned unexpected tenant A metrics: {operations_a}")
    if operations_b["storage"]["used_bytes"] != 999:
        raise AssertionError(f"Admin operations snapshot mixed storage usage across tenants: {operations_b}")
    if operations_a["provider_usage_30d"]["settled_usd"] != 0:
        raise AssertionError("Admin operations snapshot included another tenant's provider spend")

    memo_identity = memo_request("smoke-org-a", "smoke-user-a", "admin")
    saved_revision = create_memo_revision(
        "smoke-evaluation-a",
        MemoRevisionWrite(expected_version=1, content={"markdown": "Partner-reviewed thesis."}),
        memo_identity,
    )
    if saved_revision["version"] != 2:
        raise AssertionError(f"Memo revision did not append after seeded version: {saved_revision}")
    try:
        create_memo_revision(
            "smoke-evaluation-a",
            MemoRevisionWrite(expected_version=1, content={"markdown": "Stale overwrite."}),
            memo_identity,
        )
    except HTTPException as exc:
        if exc.status_code != 409 or exc.detail.get("current_version") != 2:
            raise
    else:
        raise AssertionError("A stale memo revision unexpectedly overwrote the latest revision")

    with psycopg.connect(owner_url) as owner:
        owner.execute("INSERT INTO vc_users(id,email,display_name) VALUES ('smoke-member-a','member-a@example.invalid','Member A')")
        owner.execute("INSERT INTO vc_memberships(id,organization_id,user_id,role) VALUES ('smoke-member-user-a','smoke-org-a','smoke-member-a','member')")
        owner.execute("INSERT INTO vc_users(id,email,display_name) VALUES ('smoke-viewer-a','viewer-a@example.invalid','Viewer A')")
        owner.execute("INSERT INTO vc_memberships(id,organization_id,user_id,role) VALUES ('smoke-viewer-member-a','smoke-org-a','smoke-viewer-a','viewer')")
        for job_id, creator, preview_id in (
            ("smoke-viewer-source-job-a", "smoke-viewer-a", "smoke-viewer-preview-a"),
            ("smoke-admin-source-job-a", "smoke-user-a", "smoke-admin-preview-a"),
        ):
            owner.execute(
                """INSERT INTO vc_jobs(id,organization_id,job_type,status,created_by)
                   VALUES (%s,'smoke-org-a','sourcing_preview','succeeded',%s)""",
                (job_id, creator),
            )
            owner.execute(
                """INSERT INTO vc_job_events(organization_id,job_id,event_type)
                   VALUES ('smoke-org-a',%s,'smoke')""",
                (job_id,),
            )
            owner.execute(
                """INSERT INTO vc_signal_previews(organization_id,preview_id,actor_user_id,signals,expires_at,job_id)
                   VALUES ('smoke-org-a',%s,%s,'[]'::jsonb,now()+interval '1 hour',%s)""",
                (preview_id, creator, job_id),
            )
        owner.execute(
            "INSERT INTO vc_audit_events(id,organization_id,actor_user_id,action) VALUES ('smoke-viewer-audit','smoke-org-a','smoke-viewer-a','viewer action')"
        )

    viewer_request = memo_request("smoke-org-a", "smoke-viewer-a", "viewer")
    current_context = get_current_context(viewer_request)
    if current_context["organization_id"] != "smoke-org-a" or current_context["user_id"] != "smoke-viewer-a":
        raise AssertionError("Current-context route returned identity from another organization")
    with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
        admin_audit = runtime.execute("SELECT action FROM vc_audit_events ORDER BY action").fetchall()
    with tenant_connection("smoke-org-a", "smoke-viewer-a") as runtime:
        viewer_audit = runtime.execute("SELECT action FROM vc_audit_events ORDER BY action").fetchall()
    if admin_audit != [("created memo revision",), ("smoke",), ("viewer action",)]:
        raise AssertionError(f"Admin could not read the complete tenant audit trail: {admin_audit}")
    if viewer_audit != [("viewer action",)]:
        raise AssertionError(f"Viewer audit visibility escaped actor-only scope: {viewer_audit}")
    if get_company("smoke-company-a", viewer_request)["company"]["company_id"] != "smoke-company-a":
        raise AssertionError("Viewer could not read an in-tenant company dossier")
    viewer_dossier = get_company("smoke-company-a", viewer_request)
    for resource in ("notes", "decisions", "tasks", "ratings"):
        if not viewer_dossier[resource]:
            raise AssertionError(f"Viewer could not read collaboration resource {resource}")
    if list_memo_revisions("smoke-evaluation-a", viewer_request)["latest_version"] != 2:
        raise AssertionError("Viewer could not read memo history")
    viewer_pages = get_artifact_pages("smoke-artifact-a", viewer_request)["pages"]
    if viewer_pages != [{"page_number": 1, "text": "page text", "extraction_method": "selectable_text"}]:
        raise AssertionError(f"Viewer could not read artifact pages: {viewer_pages}")
    fake_download_storage = SimpleNamespace(
        create_download_url=lambda object_key: f"https://storage.example/signed/{object_key}?token=smoke"
    )
    with patch.object(SupabasePrivateStorage, "from_environment", return_value=fake_download_storage):
        viewer_download = get_artifact_download("smoke-artifact-a", viewer_request)
    if viewer_download["filename"] != "smoke-deck.pdf" or viewer_download["expires_in_seconds"] != 300:
        raise AssertionError(f"Viewer could not receive an authorized private artifact link: {viewer_download}")
    viewer_package = export_ic_package(
        "smoke-company-a", "smoke-evaluation-a", viewer_request, format="markdown",
    )
    if viewer_package.status_code != 200 or b"Acme A" not in viewer_package.body:
        raise AssertionError("Viewer could not export an in-tenant IC package")
    if [item["company_id"] for item in search_companies(
        viewer_request, q="", sector=None, stage=None, limit=25, cursor=None,
    )["results"]] != ["smoke-company-a"]:
        raise AssertionError("Company search exposed a record from another tenant")
    if {signal["signal_id"] for signal in list_sourcing_signals(viewer_request, limit=100)["signals"]} != {"smoke-signal-a"}:
        raise AssertionError("Sourcing queue exposed a signal from another tenant")
    if {search["saved_search_id"] for search in list_saved_searches(viewer_request)["saved_searches"]} != {"smoke-search-a"}:
        raise AssertionError("Saved searches exposed a record from another tenant")
    if {scenario["scenario_id"] for scenario in list_decision_scenarios(viewer_request)["scenarios"]} != {"smoke-scenario-a"}:
        raise AssertionError("Decision scenarios exposed a record from another tenant")
    if {scenario["scenario_id"] for scenario in list_decision_scenarios(
        memo_request("smoke-org-b", "smoke-user-b", "admin"),
    )["scenarios"]} != {"smoke-scenario-b"}:
        raise AssertionError("Organization B could not read only its own decision scenario")
    if {watch["watchlist_id"] for watch in list_watchlist(viewer_request)["watchlists"]} != {"smoke-watchlist-a"}:
        raise AssertionError("Watchlist exposed a record from another tenant")
    if {member["user_id"] for member in list_organization_members(viewer_request)["members"]} != {"smoke-user-a", "smoke-member-a", "smoke-viewer-a"}:
        raise AssertionError("Organization member listing exposed a user from another tenant")
    if {item["notification_id"] for item in list_notifications(viewer_request)["notifications"]} != {"smoke-outbox-a"}:
        raise AssertionError("Notification listing exposed a record from another tenant")
    viewer_job_list = {item["job_id"] for item in list_recent_jobs(viewer_request, limit=50)["jobs"]}
    if viewer_job_list != {"smoke-job-a", "smoke-viewer-source-job-a"}:
        raise AssertionError(f"Recent jobs were not constrained by tenant and sourcing-job creator: {viewer_job_list}")
    if get_job_status("smoke-viewer-source-job-a", viewer_request)["status"] != "succeeded":
        raise AssertionError("Viewer could not read their own sourcing-job status")
    if not get_job_events("smoke-viewer-source-job-a", viewer_request, after=0)["events"]:
        raise AssertionError("Viewer could not read their own sourcing-job events")
    if get_sourcing_preview("smoke-viewer-source-job-a", viewer_request)["preview_id"] != "smoke-viewer-preview-a":
        raise AssertionError("Viewer could not read their own sourcing preview")
    if {
        item["company_id"]
        for item in semantic_search_companies(viewer_request, q="Acme", limit=20)["results"]
    } != {"smoke-company-a"}:
        raise AssertionError("Semantic company search exposed a record from another tenant")
    for cross_tenant_read in (
        lambda: get_company("smoke-company-b", viewer_request),
        lambda: get_sourcing_preview("smoke-job-b", viewer_request),
        lambda: get_sourcing_preview("smoke-admin-source-job-a", viewer_request),
        lambda: get_job_status("smoke-job-b", viewer_request),
        lambda: get_job_status("smoke-admin-source-job-a", viewer_request),
        lambda: get_job_events("smoke-job-b", viewer_request, after=0),
        lambda: get_job_events("smoke-admin-source-job-a", viewer_request, after=0),
        lambda: get_artifact_pages("smoke-artifact-b", viewer_request),
        lambda: get_artifact_download("smoke-artifact-b", viewer_request),
        lambda: export_ic_package("smoke-company-b", "smoke-evaluation-b", viewer_request, format="markdown"),
        lambda: get_organization_export_status("smoke-job-b", memo_identity),
    ):
        try:
            cross_tenant_read()
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
        else:
            raise AssertionError("A cross-tenant read did not return a tenant-safe 404")
    for cross_tenant_mutation in (
        lambda: delete_saved_search("smoke-search-b", memo_identity),
        lambda: remove_watchlist_company("smoke-watchlist-b", memo_identity),
        lambda: create_company_note(
            "smoke-company-b", CompanyNoteCreate(body="cross-tenant"), memo_identity,
            idempotency_key="cross-tenant-note-001",
        ),
        lambda: update_company_stage(
            "smoke-company-b", CompanyStagePatch(expected_version=1, pipeline_stage="review"), memo_identity,
        ),
        lambda: create_ic_decision(
            "smoke-company-b",
            IcDecisionCreate(outcome="pass", rationale="cross-tenant", evaluation_id="smoke-evaluation-b"),
            memo_identity,
            idempotency_key="cross-tenant-decision-001",
        ),
        lambda: write_company_rating(
            "smoke-company-b", CompanyRatingWrite(expected_version=0, score=3), memo_identity,
        ),
        lambda: create_company_task(
            "smoke-company-b", CompanyTaskCreate(title="cross-tenant"), memo_identity,
            idempotency_key="cross-tenant-task-001",
        ),
        lambda: update_company_task(
            "smoke-company-b", "smoke-task-b", CompanyTaskPatch(expected_version=1, status="done"), memo_identity,
        ),
        lambda: review_sourcing_signals(
            SourcingReviewBatch(preview_id="smoke-preview-record-b", accepted_ids=["smoke-signal-b"], dismissed_ids=[]),
            memo_identity,
        ),
    ):
        try:
            cross_tenant_mutation()
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
        else:
            raise AssertionError("A cross-tenant mutation did not return a tenant-safe 404")
    try:
        promote_sourcing_signal(
            "smoke-signal-b",
            SignalPromotionRequest(company_name="Acme B", external_processing_acknowledged=True),
            memo_identity,
            SimpleNamespace(headers={}),
            "cross-tenant-promotion-001",
        )
    except HTTPException as exc:
        if exc.status_code != 409:
            raise
    else:
        raise AssertionError("Another organization's sourcing signal was promoted")
    with psycopg.connect(owner_url) as owner:
        signal_status = owner.execute(
            "SELECT status FROM vc_signals WHERE organization_id='smoke-org-b' AND id='smoke-signal-b'"
        ).fetchone()
    if signal_status != ("raw",):
        raise AssertionError("Cross-tenant sourcing requests changed the source organization's signal")
    for viewer_mutation in (
        lambda: create_company_note(
            "smoke-company-a", CompanyNoteCreate(body="Viewer must not write"),
            viewer_request, idempotency_key="viewer-note-key-001",
        ),
        lambda: update_organization_budget(
            OrganizationBudgetUpdate(daily_limit_usd=1, monthly_limit_usd=10), viewer_request,
        ),
        lambda: get_slack_integration(viewer_request),
        lambda: get_organization_budget(viewer_request),
        lambda: get_operations_overview(viewer_request),
        lambda: get_organization_export_status("smoke-job-a", viewer_request),
    ):
        try:
            viewer_mutation()
        except HTTPException as exc:
            if exc.status_code != 403:
                raise
        else:
            raise AssertionError("Viewer performed a protected mutation")

    member_request = memo_request("smoke-org-a", "smoke-member-a", "member")
    if get_company("smoke-company-a", member_request)["company"]["company_id"] != "smoke-company-a":
        raise AssertionError("An active organization member could not read the company dossier")
    member_note = create_company_note(
        "smoke-company-a", CompanyNoteCreate(body="Member-authored collaboration note."),
        member_request, idempotency_key="member-note-smoke-001",
    )
    if member_note["note"]["author_id"] != "smoke-member-a":
        raise AssertionError("Member note was not persisted with member authorship")
    member_decision = create_ic_decision(
        "smoke-company-a",
        IcDecisionCreate(outcome="continue_diligence", rationale="Member smoke review", evaluation_id="smoke-evaluation-a"),
        member_request,
        idempotency_key="member-decision-smoke-001",
    )
    if member_decision["decision"]["decided_by"] != "smoke-member-a":
        raise AssertionError("Member IC decision was not persisted with member attribution")
    member_rating = write_company_rating(
        "smoke-company-a", CompanyRatingWrite(expected_version=0, score=4, rationale="Member conviction"),
        member_request,
    )
    if member_rating["rating"]["rater_user_id"] != "smoke-member-a":
        raise AssertionError("Member conviction rating was not persisted for the member")
    member_task = create_company_task(
        "smoke-company-a", CompanyTaskCreate(title="Member diligence task"), member_request,
        idempotency_key="member-task-smoke-001",
    )
    if member_task["task"]["created_by"] != "smoke-member-a":
        raise AssertionError("Member diligence task was not persisted with member authorship")
    edited_task = update_company_task(
        "smoke-company-a", "smoke-task-a", CompanyTaskPatch(expected_version=1, status="in_progress"),
        member_request,
    )
    if edited_task["task"]["updated_by"] != "smoke-member-a":
        raise AssertionError("Member could not update an in-tenant diligence task")
    member_search = create_saved_search(
        SavedSearchCreate(name="Member search", query="Acme", filters={"sector": "climate"}),
        member_request,
    )
    if member_search["saved_search_id"] not in {
        item["saved_search_id"] for item in list_saved_searches(member_request)["saved_searches"]
    }:
        raise AssertionError("Member saved search was not visible after creation")
    scenario = create_decision_scenario(
        DecisionScenarioWrite(name="Member conviction mix", assumptions={"team_conviction": 55, "evidence_linkage": 45}, company_ids=["smoke-company-a"]),
        member_request,
    )
    scenario_id = scenario["scenario_id"]
    if scenario["created_by"] != "smoke-member-a" or scenario["version"] != 1:
        raise AssertionError("Member decision scenario was not persisted with correct attribution/version")
    try:
        create_decision_scenario(
            DecisionScenarioWrite(name="Viewer scenario", assumptions={"weight": 50}, company_ids=[]),
            viewer_request,
        )
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
    else:
        raise AssertionError("Viewer unexpectedly created a decision scenario")
    updated_scenario = update_decision_scenario(
        scenario_id,
        DecisionScenarioWrite(name="Member conviction mix", assumptions={"team_conviction": 50, "evidence_linkage": 50}, company_ids=["smoke-company-a"], expected_version=1),
        member_request,
    )
    if updated_scenario["version"] != 2 or updated_scenario["updated_by"] != "smoke-member-a":
        raise AssertionError("Member decision scenario update did not increment version and attribution")
    try:
        update_decision_scenario(
            scenario_id,
            DecisionScenarioWrite(name="stale", assumptions={"team_conviction": 1}, company_ids=[], expected_version=1),
            member_request,
        )
    except HTTPException as exc:
        if exc.status_code != 409:
            raise
    else:
        raise AssertionError("Stale scenario update did not conflict")
    delete_decision_scenario(scenario_id, member_request, expected_version=2)
    watchlist_response = add_watchlist_company(WatchlistCreate(company_id="smoke-company-a"), member_request)
    if watchlist_response["created"] is not False:
        raise AssertionError("Duplicate member watchlist add did not resolve to the existing in-tenant entry")

    invited_email = "new-partner@example.invalid"
    invitation = create_invitation(
        InvitationCreate(email=invited_email, role="member"), memo_identity,
    )
    token = invitation["token"]
    invitee_id = "smoke-invitee-a"
    invitee_request = memo_request("smoke-org-a", invitee_id, "member", invited_email)
    for invalid_request in (
        memo_request("smoke-org-a", invitee_id, "member", "different-account@example.invalid"),
        memo_request("smoke-org-b", invitee_id, "member", invited_email),
    ):
        try:
            accept_invitation(InvitationAccept(token=token), invalid_request)
        except HTTPException as exc:
            if exc.status_code != 400:
                raise
        else:
            raise AssertionError("Invitation token was accepted for the wrong email or organization")
    accepted_invitation = accept_invitation(InvitationAccept(token=token), invitee_request)
    if accepted_invitation != {"organization_id": "smoke-org-a", "role": "member", "status": "accepted"}:
        raise AssertionError(f"Valid invitation acceptance returned an unexpected result: {accepted_invitation}")
    if current_membership(invitee_request.state.identity) != "member":
        raise AssertionError("Accepted invitee did not receive an active member role")
    if current_membership(memo_request("smoke-org-b", invitee_id, "member", invited_email).state.identity) is not None:
        raise AssertionError("Invite acceptance created membership in an uninvited organization")
    try:
        accept_invitation(InvitationAccept(token=token), invitee_request)
    except HTTPException as exc:
        if exc.status_code != 400:
            raise
    else:
        raise AssertionError("A one-time invitation token was accepted more than once")

    revoked_invitation = create_invitation(
        InvitationCreate(email="revoked-partner@example.invalid", role="viewer"), memo_identity,
    )
    if not any(item["invitation_id"] == revoked_invitation["invitation_id"] and item["status"] == "pending"
               for item in list_organization_invitations(memo_identity)["invitations"]):
        raise AssertionError("New pending invitation was not visible to the organization admin")
    revoked = revoke_organization_invitation(revoked_invitation["invitation_id"], memo_identity)
    if revoked["status"] != "revoked":
        raise AssertionError("Pending invitation could not be revoked")
    try:
        accept_invitation(
            InvitationAccept(token=revoked_invitation["token"]),
            memo_request("smoke-org-a", "smoke-revoked-invitee", "member", "revoked-partner@example.invalid"),
        )
    except HTTPException as exc:
        if exc.status_code != 400:
            raise
    else:
        raise AssertionError("Revoked invitation was accepted")

    if get_organization_budget(memo_identity).get("spending_enabled") is not False:
        raise AssertionError("Admin budget read did not preserve the disabled-by-default state")
    memo_history = list_memo_revisions("smoke-evaluation-a", memo_identity)["revisions"]
    if len(memo_history) != 2:
        raise AssertionError("Memo revision history did not retain both immutable revisions")
    if any(revision["author_id"] != "smoke-user-a" for revision in memo_history):
        raise AssertionError("Memo revision author attribution is missing under user-row RLS")
    try:
        list_memo_revisions("smoke-evaluation-a", memo_request("smoke-org-b", "smoke-user-b", "admin"))
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
    else:
        raise AssertionError("A second organization read another tenant's memo history")
    try:
        create_memo_revision(
            "smoke-evaluation-a",
            MemoRevisionWrite(expected_version=2, content={"markdown": "Viewer edit."}),
            memo_request("smoke-org-a", "smoke-user-a", "viewer"),
        )
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
    else:
        raise AssertionError("Viewer unexpectedly created a memo revision")

    rejected = False
    try:
        with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
            runtime.execute(
                """INSERT INTO vc_companies(id,organization_id,name,normalized_name,created_by)
                   VALUES ('smoke-cross-write','smoke-org-b','Cross','cross','smoke-user-b')"""
            )
    except psycopg.errors.InsufficientPrivilege:
        rejected = True
    if not rejected:
        raise AssertionError("Runtime role wrote a company into another tenant")

    with psycopg.connect(runtime_url) as runtime:
        flags = runtime.execute(
            """SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole, rolreplication
               FROM pg_roles WHERE rolname = current_user"""
        ).fetchone()
        if flags != (False, False, False, False, False):
            raise AssertionError(f"Runtime role has elevated PostgreSQL attributes: {flags}")
        ddl_privileges = runtime.execute(
            """SELECT has_schema_privilege(current_user, 'public', 'CREATE'),
                      has_database_privilege(current_user, current_database(), 'CREATE')"""
        ).fetchone()
        if ddl_privileges != (False, False):
            raise AssertionError(f"Runtime role can create database/schema objects: {ddl_privileges}")
        immutable_table_privileges = runtime.execute(
            """SELECT has_table_privilege(current_user,'vc_artifacts','UPDATE'),
                      has_table_privilege(current_user,'vc_artifacts','DELETE'),
                      has_table_privilege(current_user,'vc_artifact_pages','UPDATE'),
                      has_table_privilege(current_user,'vc_artifact_pages','DELETE'),
                      has_table_privilege(current_user,'vc_memo_revisions','UPDATE'),
                      has_table_privilege(current_user,'vc_memo_revisions','DELETE'),
                      has_table_privilege(current_user,'vc_semantic_embedding_reservations','SELECT')"""
        ).fetchone()
        if immutable_table_privileges != (False, False, False, False, False, False, False):
            raise AssertionError(f"Runtime role can mutate immutable records or read protected semantic usage: {immutable_table_privileges}")

    artifact = {
        "id": "smoke-upload-artifact-a",
        "object_key": "smoke-private/deck.pdf",
        "filename": "smoke-deck.pdf",
        "content_type": "application/pdf",
        "byte_size": 128,
        "sha256": hashlib.sha256(b"D" * 128).hexdigest(),
        "storage_fingerprint": "smoke-storage-fingerprint-a",
        "pages": [{"page_number": 1, "text": "Grounded page one.", "extraction_method": "selectable_text"}],
    }
    repository = PostgresJobRepository()
    reservation = repository.reserve_artifact_storage(
        organization_id="smoke-org-a", user_id="smoke-user-a",
        idempotency_key="smoke-artifact-upload-1", fingerprint=artifact["storage_fingerprint"], byte_size=artifact["byte_size"],
    )
    if reservation != "reserved":
        raise AssertionError(f"Expected fresh storage reservation, got {reservation}")
    upload_request = {
        "founder_name": "Smoke Founder",
        "company_name": "Acme A",
        "deck_text": "[Page 1]\nGrounded page one.",
        "external_processing_acknowledged": True,
        "intent": "new_deck_version",
        "company_id": "smoke-company-a",
        "artifact": artifact,
    }
    queued = repository.create_evaluation(
        organization_id="smoke-org-a", user_id="smoke-user-a",
        idempotency_key="smoke-artifact-upload-1", request=upload_request,
    )
    with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
        runtime.execute(
            """INSERT INTO vc_jobs(id,organization_id,job_type,status,created_by)
               VALUES ('smoke-unsupported-job','smoke-org-a','unsupported_smoke','queued','smoke-user-a')"""
        )
    claimed = repository.claim_next("smoke-org-a", "artifact-smoke")
    if claimed is None or claimed.job_id != queued["job_id"] or claimed.job_type != "evaluation":
        raise AssertionError(f"Worker claimed an unsupported job type before an evaluation: {claimed}")
    if repository.claim_next("smoke-org-a", "artifact-smoke") is not None:
        raise AssertionError("Worker claimed a job type that has no registered processor")
    lease = claimed
    work = PostgresJobRepository().load_evaluation_work(lease)
    if work["input"].get("deck_text") != "[Page 1]\nGrounded page one.":
        raise AssertionError("Worker did not recover deck text from tenant-scoped artifact pages")
    if work["input"].get("source_pages") != artifact["pages"]:
        raise AssertionError("Worker did not receive page-level artifact provenance")
    source_job = repository.enqueue_sourcing_preview(
        organization_id="smoke-org-a", user_id="smoke-user-a",
        idempotency_key="smoke-sourcing-1", query="  climate   software ",
        sources=["github", "arxiv", "github"], max_results=8,
    )
    source_replay = repository.enqueue_sourcing_preview(
        organization_id="smoke-org-a", user_id="smoke-user-a",
        idempotency_key="smoke-sourcing-1", query="climate software",
        sources=["github", "arxiv"], max_results=8,
    )
    if source_replay != {"job_id": source_job["job_id"], "replayed": True}:
        raise AssertionError("Sourcing preview idempotency did not replay the persisted job")
    try:
        repository.get_status("smoke-org-a", "smoke-viewer-a", source_job["job_id"])
    except JobNotFoundError:
        pass
    else:
        raise AssertionError("A different workspace member read another actor's sourcing-job status")
    try:
        repository.get_events("smoke-org-a", "smoke-viewer-a", source_job["job_id"], 0)
    except JobNotFoundError:
        pass
    else:
        raise AssertionError("A different workspace member read another actor's sourcing-job event stream")
    if repository.cancel("smoke-org-a", "smoke-viewer-a", source_job["job_id"]):
        raise AssertionError("A different workspace member cancelled an actor-owned source preview")
    if any(job["job_id"] == source_job["job_id"] for job in repository.list_recent("smoke-org-a", "smoke-viewer-a")):
        raise AssertionError("A different workspace member saw another actor's sourcing preview in their recent jobs")
    source_lease = repository.claim_next("smoke-org-a", "artifact-smoke-source")
    if source_lease is None or source_lease.job_id != source_job["job_id"] or source_lease.job_type != "sourcing_preview":
        raise AssertionError(f"Worker did not claim the durable sourcing preview: {source_lease}")
    if source_lease.created_by != "smoke-user-a":
        raise AssertionError("Sourcing preview lease did not retain its actor identity")
    sourcing_worker.run_scanners = lambda query, sources, **kwargs: SimpleNamespace(to_dict=lambda: {
        "signals": [{"signal_id": f"signal-{sources[0]}", "source": sources[0], "title": "Smoke result"}],
        "errors": {},
    })
    sourcing_worker.process_sourcing_preview(source_lease, repository)
    with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
        preview = runtime.execute(
            "SELECT actor_user_id,job_id,signals FROM vc_signal_previews WHERE organization_id=%s AND preview_id=%s",
            ("smoke-org-a", source_job["job_id"]),
        ).fetchone()
        source_status = runtime.execute(
            "SELECT status FROM vc_jobs WHERE organization_id=%s AND id=%s",
            ("smoke-org-a", source_job["job_id"]),
        ).fetchone()[0]
        if not preview or preview[0] != "smoke-user-a" or preview[1] != source_job["job_id"]:
            raise AssertionError("Sourcing results were not persisted to the actor-bound job preview")
        if len(preview[2]) != 2 or source_status != "succeeded":
            raise AssertionError("Sourcing worker did not checkpoint both sources and complete the job")
    reclaimable = repository.enqueue_sourcing_preview(
        organization_id="smoke-org-a", user_id="smoke-user-a",
        idempotency_key="smoke-sourcing-reclaim-1", query="lease recovery", sources=["github"], max_results=2,
    )
    stale_lease = repository.claim_next("smoke-org-a", "source-worker-old")
    if stale_lease is None or stale_lease.job_id != reclaimable["job_id"]:
        raise AssertionError(f"Worker did not claim the recovery fixture: {stale_lease}")
    with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
        runtime.execute(
            "UPDATE vc_jobs SET lease_expires_at=now()-interval '1 second' WHERE organization_id=%s AND id=%s",
            ("smoke-org-a", reclaimable["job_id"]),
        )
    current_lease = repository.claim_next("smoke-org-a", "source-worker-current")
    if current_lease is None or current_lease.job_id != reclaimable["job_id"]:
        raise AssertionError(f"Expired sourcing work was not reclaimed: {current_lease}")
    try:
        repository.checkpoint(stale_lease, "sources", "running", {"stale_write": True})
    except StaleLeaseError:
        pass
    else:
        raise AssertionError("A reclaimed stale worker was allowed to write a checkpoint")
    repository.checkpoint(current_lease, "sources", "running", {"in_progress_source": "github"})
    if not repository.cancel("smoke-org-a", "smoke-user-a", reclaimable["job_id"]):
        raise AssertionError("The source-job owner could not cancel the running job")
    try:
        repository.checkpoint(current_lease, "sources", "succeeded", {"completed_sources": ["github"]})
    except StaleLeaseError:
        pass
    else:
        raise AssertionError("A cancelled worker was allowed to persist a late checkpoint")
    with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
        persisted_input = runtime.execute(
            "SELECT input_json FROM vc_evaluations WHERE organization_id=%s AND id=%s",
            ("smoke-org-a", queued["evaluation_id"]),
        ).fetchone()[0]
        if isinstance(persisted_input, str):
            persisted_input = json.loads(persisted_input)
        if persisted_input.get("deck_text") != "" or "Grounded page one." in str(persisted_input):
            raise AssertionError("Uploaded deck text was duplicated into evaluation JSON")

    with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
        status = runtime.execute("SELECT status,artifact_id FROM vc_storage_reservations WHERE organization_id=%s AND idempotency_key=%s", ("smoke-org-a", "smoke-artifact-upload-1")).fetchone()
        if status != ("committed", artifact["id"]):
            raise AssertionError(f"Storage reservation was not committed with the artifact: {status}")
        runtime.execute("UPDATE vc_organization_budgets SET storage_limit_bytes=129 WHERE organization_id=%s", ("smoke-org-a",))
    try:
        repository.reserve_artifact_storage(
            organization_id="smoke-org-a", user_id="smoke-user-a",
            idempotency_key="smoke-over-cap-1", fingerprint="over-cap", byte_size=1,
        )
    except ArtifactStorageQuotaExceeded:
        pass
    else:
        raise AssertionError("Organization storage cap did not reject an over-limit reservation")
    os.environ["VC_BRAIN_STORAGE_MAX_BYTES"] = "1"
    try:
        repository.reserve_artifact_storage(
            organization_id="smoke-org-b", user_id="smoke-user-b",
            idempotency_key="smoke-platform-over-cap", fingerprint="platform-cap", byte_size=1,
        )
    except ArtifactStorageQuotaExceeded:
        pass
    else:
        raise AssertionError("Platform storage cap did not account for artifacts in other organizations")
    finally:
        os.environ["VC_BRAIN_STORAGE_MAX_BYTES"] = str(10 * 1024 * 1024)
    with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
        runtime.execute("UPDATE vc_organization_budgets SET storage_limit_bytes=1048576 WHERE organization_id=%s", ("smoke-org-a",))
        runtime.execute(
            """UPDATE vc_organization_exports
               SET object_key='smoke-private/export.zip', byte_size=950000,
                   sha256=%s, completed_at=now(), expires_at=now()+interval '7 days'
               WHERE organization_id=%s AND id=%s""",
            ("b" * 64, "smoke-org-a", "smoke-export-a"),
        )
    try:
        repository.reserve_artifact_storage(
            organization_id="smoke-org-a", user_id="smoke-user-a",
            idempotency_key="smoke-export-quota-over-cap", fingerprint="export-quota", byte_size=100000,
        )
    except ArtifactStorageQuotaExceeded:
        pass
    else:
        raise AssertionError("Unexpired organization export bytes were omitted from the tenant storage quota")
    with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
        runtime.execute(
            "UPDATE vc_organization_exports SET completed_at=now()-interval '2 seconds', expires_at=now()-interval '1 second' WHERE organization_id=%s AND id=%s",
            ("smoke-org-a", "smoke-export-a"),
        )
    if repository.reserve_artifact_storage(
        organization_id="smoke-org-a", user_id="smoke-user-a",
        idempotency_key="smoke-export-quota-expired", fingerprint="export-quota-expired", byte_size=100000,
    ) != "reserved":
        raise AssertionError("Expired organization export bytes continued to consume the tenant storage quota")
    repository.cancel_artifact_storage_reservation(
        organization_id="smoke-org-a", user_id="smoke-user-a", idempotency_key="smoke-export-quota-expired",
    )
    class ExpiredExportStorage:
        def __init__(self): self.deleted = []
        def delete_if_exists(self, object_key): self.deleted.append(object_key)
    expired_storage = ExpiredExportStorage()
    if repository.reap_expired_organization_exports(
        organization_id="smoke-org-a", user_id="smoke-user-a", storage=expired_storage,
    ) != 1 or expired_storage.deleted != ["smoke-private/export.zip"]:
        raise AssertionError("Expired organization export did not remove its private object and metadata")
    repository.reserve_artifact_storage(
        organization_id="smoke-org-a", user_id="smoke-user-a",
        idempotency_key="smoke-cancel-reservation", fingerprint="cancel-me", byte_size=32,
    )
    repository.cancel_artifact_storage_reservation(
        organization_id="smoke-org-a", user_id="smoke-user-a", idempotency_key="smoke-cancel-reservation",
    )
    if repository.reserve_artifact_storage(
        organization_id="smoke-org-a", user_id="smoke-user-a",
        idempotency_key="smoke-cancel-reservation", fingerprint="cancel-me", byte_size=32,
    ) != "reserved":
        raise AssertionError("Cancelled upload reservation could not be safely reused")
    repository.reserve_artifact_storage(
        organization_id="smoke-org-a", user_id="smoke-user-a",
        idempotency_key="smoke-stale-unlinked", fingerprint="stale-unlinked", byte_size=64,
    )
    repository.set_artifact_storage_object_key(
        organization_id="smoke-org-a", user_id="smoke-user-a",
        idempotency_key="smoke-stale-unlinked", object_key="smoke-private/orphan.pdf",
    )
    with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
        runtime.execute(
            "UPDATE vc_storage_reservations SET created_at=now()-interval '2 days' WHERE organization_id=%s AND idempotency_key=%s",
            ("smoke-org-a", "smoke-stale-unlinked"),
        )
        runtime.execute(
            "UPDATE vc_storage_reservations SET status='reserved',artifact_id=NULL,created_at=now()-interval '2 days' WHERE organization_id=%s AND idempotency_key=%s",
            ("smoke-org-a", "smoke-artifact-upload-1"),
        )
    deleted_objects = []
    class SmokeStorage:
        def delete_if_exists(self, key):
            deleted_objects.append(key)
    recovered = repository.reconcile_stale_artifact_storage_reservations(
        organization_id="smoke-org-a", user_id="smoke-user-a", storage=SmokeStorage(),
        older_than_seconds=3600, batch_size=10,
    )
    with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
        orphan_status = runtime.execute(
            "SELECT status FROM vc_storage_reservations WHERE organization_id=%s AND idempotency_key=%s",
            ("smoke-org-a", "smoke-stale-unlinked"),
        ).fetchone()[0]
        linked_status = runtime.execute(
            "SELECT status FROM vc_storage_reservations WHERE organization_id=%s AND idempotency_key=%s",
            ("smoke-org-a", "smoke-artifact-upload-1"),
        ).fetchone()[0]
    if recovered != 1 or deleted_objects != ["smoke-private/orphan.pdf"] or orphan_status != "cancelled":
        raise AssertionError("Stale unlinked storage reservation was not safely reclaimed")
    if linked_status != "reserved":
        raise AssertionError("Recovery released a reservation linked to a durable job")
    with psycopg.connect(owner_url) as owner:
        # Accepted signals promote atomically into a canonical company and
        # evaluation, and their evidence survives the worker's intake reload.
        with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
            runtime.execute(
                "UPDATE vc_signals SET status='accepted',reviewed_by=%s,reviewed_at=now() WHERE organization_id=%s AND id=%s",
                ("smoke-user-a", "smoke-org-a", "smoke-signal-a"),
            )
        promotion_request = {
            "founder_name": "Founder not identified", "company_name": "Signal Startup A",
            "deck_text": "Scout context", "external_processing_acknowledged": True,
            "intent": "new_company", "company_id": None, "source_signal_id": "smoke-signal-a",
        }
        promoted = repository.create_evaluation(
            organization_id="smoke-org-a", user_id="smoke-user-a",
            idempotency_key="smoke-signal-promotion-1", request=promotion_request,
        )
        replayed_promotion = repository.create_evaluation(
            organization_id="smoke-org-a", user_id="smoke-user-a",
            idempotency_key="smoke-signal-promotion-1", request=promotion_request,
        )
        if replayed_promotion != {**promoted, "replayed": True}:
            raise AssertionError("Signal-promotion submission did not replay the same diligence record")
        with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
            promoted_row = runtime.execute(
                "SELECT promoted_company_id,promoted_evaluation_id FROM vc_signals WHERE organization_id=%s AND id=%s",
                ("smoke-org-a", "smoke-signal-a"),
            ).fetchone()
            evidence = runtime.execute(
                "SELECT id,source_url,excerpt,provenance FROM vc_evidence WHERE organization_id=%s AND evaluation_id=%s",
                ("smoke-org-a", promoted["evaluation_id"]),
            ).fetchone()
        if promoted_row != (promoted["company_id"], promoted["evaluation_id"]):
            raise AssertionError("Accepted signal was not linked to its promoted company and evaluation")
        if not evidence or evidence[1] != "https://example.com/smoke-signal" or evidence[3] != "retrieved_observation":
            raise AssertionError("Promoted signal was not retained as linked retrieved evidence")

        promotion_lease = repository.claim_next("smoke-org-a", "signal-promotion-worker")
        if promotion_lease is None or promotion_lease.job_id != promoted["job_id"]:
            raise AssertionError("Worker did not claim the promoted diligence evaluation")
        from api.worker import _record_from_work
        promoted_work = repository.load_evaluation_work(promotion_lease)
        restored_record = _record_from_work(promoted_work)
        if not restored_record.source_evidence or restored_record.source_evidence[0].evidence_id != evidence[0]:
            raise AssertionError("Evaluation reload dropped promoted signal evidence")
        if not repository.cancel("smoke-org-a", "smoke-user-a", promoted["job_id"]):
            raise AssertionError("Could not cleanly cancel the promoted-evaluation smoke job")

        # Cancelling while provider work may be in flight must retain a
        # conservative charge and keep the run recoverable for an explicit
        # review. The worker lease is fenced before it can settle or persist.
        cancel_request = {
            "founder_name": "Smoke Founder", "company_name": "Cancel Recovery Startup",
            "deck_text": "Cancellation uncertainty fixture", "external_processing_acknowledged": True,
            "intent": "new_company", "company_id": None,
        }
        cancellable = repository.create_evaluation(
            organization_id="smoke-org-a", user_id="smoke-user-a",
            idempotency_key="smoke-eval-cancel-uncertain-1", request=cancel_request,
        )
        cancellable_lease = repository.claim_next("smoke-org-a", "evaluation-worker-cancelled")
        if cancellable_lease is None or cancellable_lease.job_id != cancellable["job_id"]:
            raise AssertionError("Worker did not claim the cancellation uncertainty fixture")
        cancellation_reservation_id = "smoke-eval-cancel-reservation"
        with psycopg.connect(owner_url) as reservation_owner:
            reservation_owner.execute(
                "INSERT INTO vc_usage_reservations(id,organization_id,job_id,provider,estimated_usd) VALUES (%s,%s,%s,%s,1)",
                (cancellation_reservation_id, "smoke-org-a", cancellable["job_id"],
                 f"evaluation_attempt_{cancellable_lease.attempt_count}"),
            )
            reservation_owner.execute(
                "INSERT INTO vc_platform_usage_reservations(id,organization_id,job_id,attempt_count,estimated_usd) VALUES (%s,%s,%s,%s,1)",
                (cancellation_reservation_id, "smoke-org-a", cancellable["job_id"],
                 cancellable_lease.attempt_count),
            )
        if not repository.cancel("smoke-org-a", "smoke-user-a", cancellable["job_id"]):
            raise AssertionError("Could not cancel the in-flight evaluation")
        with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
            cancelled_state = runtime.execute(
                """SELECT job.status,evaluation.status,reservation.settled_usd,
                          reservation.outcome_uncertain
                   FROM vc_jobs AS job
                   JOIN vc_evaluations AS evaluation
                     ON evaluation.organization_id=job.organization_id
                    AND evaluation.id=job.payload->>'evaluation_id'
                   JOIN vc_usage_reservations AS reservation
                     ON reservation.organization_id=job.organization_id AND reservation.job_id=job.id
                   WHERE job.organization_id=%s AND job.id=%s""",
                ("smoke-org-a", cancellable["job_id"]),
            ).fetchone()
        with psycopg.connect(owner_url) as cancellation_owner:
            platform_cancel_state = cancellation_owner.execute(
                """SELECT settled_usd,outcome_uncertain FROM vc_platform_usage_reservations
                   WHERE organization_id=%s AND job_id=%s AND attempt_count=%s""",
                ("smoke-org-a", cancellable["job_id"], cancellable_lease.attempt_count),
            ).fetchone()
        if cancelled_state != ("awaiting_review", "awaiting_review", 1, True) or platform_cancel_state != (1, True):
            raise AssertionError(
                "Cancellation did not preserve review state and uncertain charge: "
                f"tenant={cancelled_state} platform={platform_cancel_state}"
            )
        try:
            repository.heartbeat(cancellable_lease)
        except StaleLeaseError:
            pass
        else:
            raise AssertionError("Cancelled worker unexpectedly retained its lease")

        # Similar names are suggestions only. A human can select the existing
        # company and confirm an alias, or affirm that the candidate is distinct.
        identity_request = {
            "founder_name": "Identity Smoke Founder",
            "company_name": "Northstar Analytics Group",
            "deck_text": "Company identity fixture",
            "external_processing_acknowledged": True,
            "intent": "new_company",
            "company_id": None,
            "confirmed_distinct_company": False,
            "confirm_company_alias": False,
        }
        canonical = repository.create_evaluation(
            organization_id="smoke-org-a", user_id="smoke-user-a",
            idempotency_key="smoke-identity-canonical-1", request=identity_request,
        )
        if not repository.cancel("smoke-org-a", "smoke-user-a", canonical["job_id"]):
            raise AssertionError("Could not clean up the company-identity fixture job")
        similar_request = identity_request | {"company_name": "Northstar Analytics"}
        try:
            repository.create_evaluation(
                organization_id="smoke-org-a", user_id="smoke-user-a",
                idempotency_key="smoke-identity-similar-1", request=similar_request,
            )
        except DuplicateCompanyError as exc:
            if exc.code != "possible_company_matches" or not any(
                candidate["company_id"] == canonical["company_id"]
                and candidate["match_type"] == "similar_name"
                and 0.42 <= candidate["similarity"] <= 1.0
                for candidate in exc.candidates
            ):
                raise AssertionError(f"Fuzzy candidate response was malformed: {exc.candidates}") from exc
        else:
            raise AssertionError("A likely company-name variant was created without a human decision")

        separate = repository.create_evaluation(
            organization_id="smoke-org-a", user_id="smoke-user-a",
            idempotency_key="smoke-identity-distinct-1",
            request=similar_request | {"confirmed_distinct_company": True},
        )
        if separate["company_id"] == canonical["company_id"]:
            raise AssertionError("A confirmed distinct company was silently attached to a candidate")
        with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
            recorded_decision = runtime.execute(
                """SELECT evaluation.input_json->>'confirmed_distinct_company',
                          audit.metadata->>'confirmed_distinct_company'
                   FROM vc_evaluations AS evaluation
                   JOIN vc_jobs AS job ON job.organization_id=evaluation.organization_id
                     AND job.payload->>'evaluation_id'=evaluation.id
                   JOIN vc_audit_events AS audit ON audit.organization_id=job.organization_id
                     AND audit.metadata->>'job_id'=job.id
                   WHERE evaluation.organization_id=%s AND evaluation.id=%s
                     AND audit.action='submitted evaluation'""",
                ("smoke-org-a", separate["evaluation_id"]),
            ).fetchone()
        if recorded_decision != ("true", "true"):
            raise AssertionError(f"Distinct-company decision was not attributed: {recorded_decision}")
        if not repository.cancel("smoke-org-a", "smoke-user-a", separate["job_id"]):
            raise AssertionError("Could not clean up the confirmed distinct-company job")

        namespace_company = repository.create_evaluation(
            organization_id="smoke-org-a", user_id="smoke-user-a",
            idempotency_key="smoke-identity-namespace-company-1",
            request=identity_request | {
                "company_name": "Northstar Analytics LLC",
                "confirmed_distinct_company": True,
            },
        )
        if not repository.cancel("smoke-org-a", "smoke-user-a", namespace_company["job_id"]):
            raise AssertionError("Could not clean up the alias namespace fixture")

        alias_request = identity_request | {
            "company_name": "Northstar Analytix",
            "intent": "new_deck_version",
            "company_id": canonical["company_id"],
            "confirm_company_alias": True,
        }
        alias_version = repository.create_evaluation(
            organization_id="smoke-org-a", user_id="smoke-user-a",
            idempotency_key="smoke-identity-alias-version-1", request=alias_request,
        )
        if alias_version["company_id"] != canonical["company_id"]:
            raise AssertionError("A human-confirmed alias did not target the selected company")
        with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
            alias_record = runtime.execute(
                """SELECT alias,company_id,created_by FROM vc_company_aliases
                   WHERE organization_id=%s AND normalized_alias=%s""",
                ("smoke-org-a", "northstar analytix"),
            ).fetchone()
        if alias_record != ("Northstar Analytix", canonical["company_id"], "smoke-user-a"):
            raise AssertionError(f"Confirmed alias provenance was not retained: {alias_record}")
        if not repository.cancel("smoke-org-a", "smoke-user-a", alias_version["job_id"]):
            raise AssertionError("Could not clean up the confirmed alias-version job")
        namespace_conflict = alias_request | {"company_name": "Northstar Analytics LLC"}
        try:
            repository.create_evaluation(
                organization_id="smoke-org-a", user_id="smoke-user-a",
                idempotency_key="smoke-identity-alias-name-conflict-1",
                request=namespace_conflict,
            )
        except DuplicateCompanyError as exc:
            if exc.code != "company_alias_conflict" or not any(
                candidate["company_id"] == namespace_company["company_id"]
                and candidate["match_type"] == "exact_name"
                for candidate in exc.candidates
            ):
                raise AssertionError(f"Alias was allowed to shadow a canonical company name: {exc.candidates}") from exc
        else:
            raise AssertionError("Alias confirmation shadowed an existing canonical company name")
        try:
            repository.create_evaluation(
                organization_id="smoke-org-a", user_id="smoke-user-a",
                idempotency_key="smoke-identity-alias-replay-1",
                request=identity_request | {"company_name": "Northstar Analytix"},
            )
        except DuplicateCompanyError as exc:
            if exc.code != "duplicate_company" or not any(
                candidate["match_type"] == "confirmed_alias"
                and candidate["company_id"] == canonical["company_id"]
                for candidate in exc.candidates
            ):
                raise AssertionError(f"Confirmed alias did not resolve to its canonical company: {exc.candidates}") from exc
        else:
            raise AssertionError("An existing alias created a duplicate company record")
        try:
            repository.create_evaluation(
                organization_id="smoke-org-a", user_id="smoke-user-a",
                idempotency_key="smoke-identity-alias-conflict-1",
                request=alias_request | {"company_id": separate["company_id"]},
            )
        except DuplicateCompanyError as exc:
            if exc.code != "company_alias_conflict":
                raise AssertionError(f"Alias collision used an unexpected error: {exc.code}") from exc
        else:
            raise AssertionError("A confirmed alias was reassigned to another company")

        # An expired attempt with an unsettled reservation must pause for human
        # review, synchronize evaluation state, and only resume on explicit retry.
        recovery_request = {
            "founder_name": "Smoke Founder", "company_name": "Crash Recovery Startup",
            "deck_text": "Recovery fixture", "external_processing_acknowledged": True,
            "intent": "new_company", "company_id": None,
            # This fixture intentionally shares generic terms with a prior
            # cancellation test company and records the human distinct choice.
            "confirmed_distinct_company": True,
        }
        recovery = repository.create_evaluation(
            organization_id="smoke-org-a", user_id="smoke-user-a",
            idempotency_key="smoke-eval-recovery-1", request=recovery_request,
        )
        crashed_lease = repository.claim_next("smoke-org-a", "evaluation-worker-crashed")
        if crashed_lease is None or crashed_lease.job_id != recovery["job_id"]:
            raise AssertionError("Worker did not claim the recovery fixture")
        with psycopg.connect(owner_url) as recovery_owner:
            reservation_id = "smoke-eval-recovery-reservation"
            recovery_owner.execute(
                "INSERT INTO vc_usage_reservations(id,organization_id,job_id,provider,estimated_usd) VALUES (%s,%s,%s,%s,1)",
                (reservation_id, "smoke-org-a", recovery["job_id"], f"evaluation_attempt_{crashed_lease.attempt_count}"),
            )
            recovery_owner.execute(
                "INSERT INTO vc_platform_usage_reservations(id,organization_id,job_id,attempt_count,estimated_usd) VALUES (%s,%s,%s,%s,1)",
                (reservation_id, "smoke-org-a", recovery["job_id"], crashed_lease.attempt_count),
            )
            recovery_owner.execute(
                "UPDATE vc_jobs SET lease_expires_at=now()-interval '1 second' WHERE organization_id=%s AND id=%s",
                ("smoke-org-a", recovery["job_id"]),
            )
        if repository.claim_next("smoke-org-a", "evaluation-worker-restart") is not None:
            raise AssertionError("Expired evaluation with uncertain provider usage was automatically reclaimed")
        with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
            paused = runtime.execute(
                "SELECT job.status,evaluation.status,reservation.settled_usd FROM vc_jobs job JOIN vc_evaluations evaluation ON evaluation.organization_id=job.organization_id AND evaluation.id=job.payload->>'evaluation_id' JOIN vc_usage_reservations reservation ON reservation.organization_id=job.organization_id AND reservation.job_id=job.id WHERE job.organization_id=%s AND job.id=%s",
                ("smoke-org-a", recovery["job_id"]),
            ).fetchone()
        if paused != ("awaiting_review", "awaiting_review", None):
            raise AssertionError(f"Uncertain evaluation recovery did not preserve review state and reservation: {paused}")
        if not repository.retry("smoke-org-a", "smoke-user-a", recovery["job_id"]):
            raise AssertionError("Explicit retry was not offered for the paused evaluation")
        retried_lease = repository.claim_next("smoke-org-a", "evaluation-worker-explicit-retry")
        if retried_lease is None or retried_lease.job_id != recovery["job_id"] or retried_lease.attempt_count != 2:
            raise AssertionError("Explicit retry did not create a new fenced attempt")
        if retried_lease.fencing_token <= crashed_lease.fencing_token:
            raise AssertionError("Explicit retry did not advance the evaluation fencing token")
        from api.evaluation_persistence import persist_evaluation_result
        from memory.models import FounderRecord
        recovered_record = FounderRecord(
            name="Smoke Founder", company_name="Crash Recovery Startup",
            source_channel="smoke", assessment_status="succeeded",
        )
        with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
            before_stale_persist = runtime.execute(
                """SELECT job.status,job.lease_owner,job.fencing_token,evaluation.status,evaluation.result_json
                   FROM vc_jobs AS job JOIN vc_evaluations AS evaluation
                     ON evaluation.organization_id=job.organization_id AND evaluation.id=job.payload->>'evaluation_id'
                   WHERE job.organization_id=%s AND job.id=%s""",
                ("smoke-org-a", recovery["job_id"]),
            ).fetchone()
        try:
            persist_evaluation_result(
                lease=crashed_lease, evaluation_id=recovery["evaluation_id"],
                record=recovered_record, usage=None, job_status="succeeded",
            )
        except StaleLeaseError:
            pass
        else:
            raise AssertionError("A stale evaluation worker was allowed to persist its final result")
        with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
            after_stale_persist = runtime.execute(
                """SELECT job.status,job.lease_owner,job.fencing_token,evaluation.status,evaluation.result_json
                   FROM vc_jobs AS job JOIN vc_evaluations AS evaluation
                     ON evaluation.organization_id=job.organization_id AND evaluation.id=job.payload->>'evaluation_id'
                   WHERE job.organization_id=%s AND job.id=%s""",
                ("smoke-org-a", recovery["job_id"]),
            ).fetchone()
        if after_stale_persist != before_stale_persist:
            raise AssertionError("Stale evaluation final persistence changed the current result or lease")
        persist_evaluation_result(
            lease=retried_lease, evaluation_id=recovery["evaluation_id"],
            record=recovered_record, usage=None, job_status="succeeded",
        )
        with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
            current_result = runtime.execute(
                """SELECT job.status,evaluation.status,evaluation.result_json->>'assessment_status'
                   FROM vc_jobs AS job JOIN vc_evaluations AS evaluation
                     ON evaluation.organization_id=job.organization_id AND evaluation.id=job.payload->>'evaluation_id'
                   WHERE job.organization_id=%s AND job.id=%s""",
                ("smoke-org-a", recovery["job_id"]),
            ).fetchone()
        if current_result != ("succeeded", "succeeded", "succeeded"):
            raise AssertionError(f"Current evaluation attempt could not persist its result: {current_result}")

        fake_storage_session = InMemoryPrivateStorageSession({
            "smoke/private-artifact-a.pdf": SEED_PRIVATE_BYTES,
            "smoke-private/deck.pdf": b"D" * 128,
        })
        fake_private_storage = SupabasePrivateStorage(
            "http://127.0.0.1:54321", "smoke-service-key", "vc-private", session=fake_storage_session,
        )
        export = repository.enqueue_organization_export(
            organization_id="smoke-org-a", user_id="smoke-user-a", idempotency_key="smoke-export-complete",
        )
        export_lease = repository.claim_next("smoke-org-a", "organization-export-worker")
        if export_lease is None or export_lease.job_id != export["job_id"] or export_lease.job_type != "organization_export":
            raise AssertionError(f"Worker did not claim the durable organization export: {export_lease}")
        export_id = export_lease.payload["export_id"]
        export_reservation_key = f"organization-export:{export_lease.job_id}:{export_lease.fencing_token}"
        with patch.object(SupabasePrivateStorage, "from_environment", return_value=fake_private_storage):
            process_organization_export(export_lease, repository)
            export_response = get_organization_export_status(
                export["job_id"], memo_request("smoke-org-a", "smoke-user-a", "admin"),
            )
        with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
            published = runtime.execute(
                """SELECT job.status,export.object_key,export.byte_size,reservation.status,reservation.organization_export_id
                   FROM vc_jobs job JOIN vc_organization_exports export ON export.organization_id=job.organization_id AND export.job_id=job.id
                   JOIN vc_storage_reservations reservation ON reservation.organization_id=job.organization_id AND reservation.idempotency_key=%s
                   WHERE job.organization_id=%s AND job.id=%s""",
                (export_reservation_key, "smoke-org-a", export["job_id"]),
            ).fetchone()
        if not published or published[0] != "succeeded" or published[1] not in fake_storage_session.objects:
            raise AssertionError(f"Organization export publication did not commit metadata and quota: {published}")
        if published[2] != len(fake_storage_session.objects[published[1]]) or published[3:] != ("committed", export_id):
            raise AssertionError(f"Organization export byte reservation did not settle: {published}")
        if export_response["status"] != "succeeded" or export_response["download_url"] != (
            f"http://127.0.0.1:54321/storage/v1/object/sign/vc-private/{quote(published[1], safe='/')}?token=smoke"
        ):
            raise AssertionError(f"Completed export did not issue its short-lived private URL: {export_response}")
        with zipfile.ZipFile(io.BytesIO(fake_storage_session.objects[published[1]])) as archive:
            entries = archive.namelist()
            company_rows = [
                json.loads(line) for line in archive.read("data/vc_companies.jsonl").decode().splitlines()
            ]
            invitation_rows = [
                json.loads(line) for line in archive.read("data/vc_invitations.jsonl").decode().splitlines()
            ]
            private_payloads = [archive.read(name) for name in entries if name.startswith("private/")]
            archive_text = "\n".join(archive.read(name).decode("utf-8") for name in entries if name.endswith(".jsonl"))
        company_ids = {row["id"] for row in company_rows}
        if (
            "smoke-company-a" not in company_ids
            or "smoke-company-b" in company_ids
            or any(row.get("organization_id") != "smoke-org-a" for row in company_rows)
        ):
            raise AssertionError("Real organization export worker included cross-tenant companies")
        if any("token_hash" in row for row in invitation_rows) or "token-a" in archive_text or "token-b" in archive_text:
            raise AssertionError("Real organization export worker leaked invitation credentials")
        if sorted(private_payloads) != sorted([SEED_PRIVATE_BYTES, b"D" * 128]):
            raise AssertionError("Real organization export worker did not package every original private artifact")
        object_key = published[1]
        with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
            runtime.execute(
                "UPDATE vc_organization_exports SET completed_at=now()-interval '2 seconds', expires_at=now()-interval '1 second' WHERE organization_id=%s AND id=%s",
                ("smoke-org-a", export_id),
            )
        if repository.reap_expired_organization_exports(
            organization_id="smoke-org-a", user_id="smoke-user-a", storage=fake_private_storage,
        ) != 1 or fake_storage_session.deleted != [object_key]:
            raise AssertionError("Expired published export did not remove its object")
        with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
            expired_publication = runtime.execute(
                """SELECT count(*) FROM vc_organization_exports export
                   JOIN vc_storage_reservations reservation ON reservation.organization_id=export.organization_id
                     AND reservation.organization_export_id=export.id
                   WHERE export.organization_id=%s AND export.id=%s""",
                ("smoke-org-a", export_id),
            ).fetchone()[0]
        if expired_publication != 0:
            raise AssertionError("Expired export metadata deletion did not cascade to its committed storage reservation")

        stale_export = repository.enqueue_organization_export(
            organization_id="smoke-org-a", user_id="smoke-user-a", idempotency_key="smoke-export-stale-fence",
        )
        stale_export_lease = repository.claim_next("smoke-org-a", "organization-export-worker-old")
        if stale_export_lease is None or stale_export_lease.job_id != stale_export["job_id"]:
            raise AssertionError(f"Worker did not claim stale-fencing export fixture: {stale_export_lease}")
        stale_export_id = stale_export_lease.payload["export_id"]
        stale_reservation_key = f"organization-export:{stale_export_lease.job_id}:{stale_export_lease.fencing_token}"
        repository.reserve_artifact_storage(
            organization_id="smoke-org-a", user_id="smoke-user-a", idempotency_key=stale_reservation_key,
            fingerprint="smoke-export-stale", byte_size=128,
        )
        with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
            runtime.execute(
                "UPDATE vc_jobs SET fencing_token=fencing_token+1 WHERE organization_id=%s AND id=%s",
                ("smoke-org-a", stale_export["job_id"]),
            )
        try:
            repository.complete_organization_export(
                stale_export_lease, export_id=stale_export_id, object_key="smoke-private/stale-export.zip", byte_size=128,
                sha256="d" * 64, reservation_key=stale_reservation_key,
            )
        except StaleLeaseError:
            pass
        else:
            raise AssertionError("A stale organization-export worker published export metadata")
        with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
            stale_state = runtime.execute(
                """SELECT export.object_key,reservation.status FROM vc_organization_exports export
                   JOIN vc_storage_reservations reservation ON reservation.organization_id=export.organization_id AND reservation.idempotency_key=%s
                   WHERE export.organization_id=%s AND export.id=%s""",
                (stale_reservation_key, "smoke-org-a", stale_export_id),
            ).fetchone()
        if stale_state != (None, "reserved"):
            raise AssertionError(f"Stale export fencing changed publication state: {stale_state}")

        member_admin_request = memo_request("smoke-org-a", "smoke-member-a", "admin", "member-a@example.invalid")
        try:
            update_organization_member(
                "smoke-user-a", MembershipRoleUpdate(role="viewer"), memo_identity,
            )
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
        else:
            raise AssertionError("Demotion of the last active admin was not blocked")
        try:
            remove_organization_member("smoke-user-a", memo_identity)
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
        else:
            raise AssertionError("Removal of the last active admin was not blocked")
        promoted = update_organization_member(
            "smoke-member-a", MembershipRoleUpdate(role="admin"), memo_identity,
        )
        if promoted["role"] != "admin":
            raise AssertionError("Admin could not promote an active teammate")
        update_organization_member(
            "smoke-user-a", MembershipRoleUpdate(role="viewer"), member_admin_request,
        )
        try:
            remove_organization_member("smoke-member-a", member_admin_request)
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
        else:
            raise AssertionError("Removal of the last active admin was not blocked")
        update_organization_member(
            "smoke-user-a", MembershipRoleUpdate(role="admin"), member_admin_request,
        )
        removed = remove_organization_member("smoke-viewer-a", memo_identity)
        if removed["status"] != "revoked" or current_membership(
            memo_request("smoke-org-a", "smoke-viewer-a", "viewer").state.identity,
        ) is not None:
            raise AssertionError("Revoked member retained active organization access")
        if "smoke-viewer-a" in {item["user_id"] for item in list_organization_members(memo_identity)["members"]}:
            raise AssertionError("Revoked user remained in active organization membership results")
        with tenant_connection("smoke-org-a", "smoke-user-a") as runtime:
            revoked_profile = runtime.execute(
                "SELECT id FROM vc_users WHERE id='smoke-viewer-a'",
            ).fetchall()
        if revoked_profile:
            raise AssertionError("Revoked member profile remained visible to the organization")
        reactivation = create_invitation(
            InvitationCreate(email="smoke-viewer-a@example.invalid", role="member"), memo_identity,
        )
        reactivated = accept_invitation(
            InvitationAccept(token=reactivation["token"]),
            memo_request("smoke-org-a", "smoke-viewer-a", "member"),
        )
        if reactivated["role"] != "member" or current_membership(
            memo_request("smoke-org-a", "smoke-viewer-a", "member").state.identity,
        ) != "member":
            raise AssertionError("A valid new invitation did not restore revoked membership")
        removed_admin = remove_organization_member("smoke-member-a", memo_identity)
        if removed_admin["status"] != "revoked" or current_membership(member_admin_request.state.identity) is not None:
            raise AssertionError("Removed administrator retained active organization access")

        owner.execute(
            "DELETE FROM vc_memberships WHERE organization_id=%s AND user_id=%s",
            ("smoke-org-a", "smoke-user-a"),
        )
        surviving_revisions = owner.execute(
            "SELECT count(*) FROM vc_memo_revisions WHERE organization_id=%s AND evaluation_id=%s",
            ("smoke-org-a", "smoke-evaluation-a"),
        ).fetchone()[0]
        if surviving_revisions != 2:
            raise AssertionError("Offboarding a member deleted immutable memo history")
    with psycopg.connect(owner_url) as owner:
        owner.execute("UPDATE vc_subscription_plans SET seat_limit=%s WHERE code='free'", (seat_limit,))
    print(f"PostgreSQL RLS, storage quota, and artifact job smoke passed for {len(TENANT_TABLES)} forced-RLS tenant tables")


if __name__ == "__main__":
    main()

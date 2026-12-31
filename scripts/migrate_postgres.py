#!/usr/bin/env python3
"""Apply checked-in PostgreSQL SQL migrations in filename order."""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path


# 0035 defines a SQL function that names a column 0039 later corrects. PostgreSQL
# rejects that body on an empty database, so its check is deferred for this one file.
# The file itself stays unedited because existing databases have recorded its hash.
DEFERRED_FUNCTION_BODY_CHECKS = {"0035_auth_identities_and_onboarding.sql"}


def main() -> None:
    database_url = os.getenv("VC_BRAIN_MIGRATION_DATABASE_URL", "").strip()
    if not database_url:
        raise SystemExit("Set VC_BRAIN_MIGRATION_DATABASE_URL to the dedicated migration-owner connection")
    runtime_role = os.getenv("VC_BRAIN_RUNTIME_DB_ROLE", "").strip()
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", runtime_role):
        raise SystemExit("Set VC_BRAIN_RUNTIME_DB_ROLE to the pre-created non-superuser runtime role name")
    try:
        import psycopg
        from psycopg import sql
    except ImportError as exc:
        raise SystemExit("Install requirements.txt, including psycopg[binary]") from exc

    root = Path(__file__).resolve().parents[1]
    migration_dir = root / "migrations" / "postgres"
    with psycopg.connect(database_url, connect_timeout=10) as connection:
        role = connection.execute(
            "SELECT rolsuper OR rolbypassrls OR rolcreatedb OR rolcreaterole OR rolreplication, "
            "rolname = current_user, rolcanlogin "
            "FROM pg_roles WHERE rolname = %s",
            (runtime_role,),
        ).fetchone()
        if not role:
            raise SystemExit(f"Runtime role {runtime_role!r} does not exist")
        if role[0]:
            raise SystemExit(
                f"Runtime role {runtime_role!r} must not have superuser, BYPASSRLS, "
                "CREATEDB, CREATEROLE, or replication privileges"
            )
        if role[1]:
            raise SystemExit("Migration owner and runtime role must be separate database roles")
        if not role[2]:
            raise SystemExit(f"Runtime role {runtime_role!r} must be a login role")
        inherited_role = connection.execute(
            """SELECT EXISTS (
                   SELECT 1 FROM pg_auth_members
                   WHERE member = (SELECT oid FROM pg_roles WHERE rolname = %s)
               )""",
            (runtime_role,),
        ).fetchone()[0]
        if inherited_role:
            raise SystemExit(
                f"Runtime role {runtime_role!r} must not inherit or be able to SET ROLE to another role"
            )
        extension_schema = connection.execute(
            "SELECT oid FROM pg_namespace WHERE nspname = 'extensions'"
        ).fetchone()
        if extension_schema and connection.execute(
            "SELECT has_schema_privilege(%s, %s, 'CREATE')",
            (runtime_role, extension_schema[0]),
        ).fetchone()[0]:
            raise SystemExit(
                f"Runtime role {runtime_role!r} must not have CREATE on the protected extensions schema"
            )
        if extension_schema:
            connection.execute(
                sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                    sql.Identifier("extensions"), sql.Identifier(runtime_role)
                )
            )
        connection.execute("SET search_path TO public, extensions, pg_temp")
        database_name = connection.execute("SELECT current_database()").fetchone()[0]
        connection.execute(
            sql.SQL("REVOKE CREATE ON DATABASE {} FROM PUBLIC, {}").format(
                sql.Identifier(database_name), sql.Identifier(runtime_role)
            )
        )
        connection.execute(
            sql.SQL("REVOKE CREATE ON SCHEMA public FROM PUBLIC, {}").format(
                sql.Identifier(runtime_role)
            )
        )
        connection.execute("""
            CREATE TABLE IF NOT EXISTS vc_schema_migrations (
                version text PRIMARY KEY,
                sha256 text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        for migration in sorted(migration_dir.glob("*.sql")):
            source = migration.read_text(encoding="utf-8")
            digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
            existing = connection.execute(
                "SELECT sha256 FROM vc_schema_migrations WHERE version = %s",
                (migration.name,),
            ).fetchone()
            if existing:
                if existing[0] != digest:
                    raise SystemExit(f"Applied migration {migration.name} was edited; add a new migration instead")
                print(f"Already applied {migration.name}")
                continue
            print(f"Applying {migration.name}")
            statements = re.sub(r"(?im)^\s*(BEGIN|COMMIT)\s*;\s*$", "", source)
            with connection.transaction():
                if migration.name in DEFERRED_FUNCTION_BODY_CHECKS:
                    connection.execute("SET LOCAL check_function_bodies = off")
                connection.execute(statements, prepare=False)
                connection.execute("SET LOCAL check_function_bodies = on")
                connection.execute(
                    "INSERT INTO vc_schema_migrations (version, sha256) VALUES (%s, %s)",
                    (migration.name, digest),
                )
        tenant_tables = [
            "vc_organizations", "vc_users", "vc_memberships", "vc_workspace_states",
            "vc_audit_events", "vc_invitations", "vc_companies", "vc_people",
            "vc_company_people", "vc_evaluations", "vc_evidence", "vc_claims",
            "vc_claim_evidence", "vc_artifacts", "vc_artifact_pages", "vc_jobs", "vc_job_stages",
            "vc_job_events", "vc_usage_reservations", "vc_organization_budgets",
            "vc_saved_searches", "vc_watchlists", "vc_notification_outbox",
            "vc_company_notes", "vc_ic_decisions", "vc_company_tasks", "vc_company_ratings",
            "vc_watchlist_observations",
            "vc_slack_integrations", "vc_signals", "vc_signal_previews", "vc_import_mappings",
            "vc_storage_reservations", "vc_memo_revisions",
            "vc_organization_exports",
            "vc_search_embeddings",
            "vc_company_aliases",
            "vc_decision_scenarios",
            "vc_tracked_metrics", "vc_metric_observations",
            "vc_organization_subscriptions", "vc_subscription_upgrade_requests",
            "vc_company_chat_messages",
            "vc_organization_sso_configs", "vc_metric_extraction_suggestions",
        ]
        connection.execute(
            sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(runtime_role))
        )
        for table_name in tenant_tables:
            connection.execute(
                sql.SQL("REVOKE ALL PRIVILEGES ON TABLE {} FROM PUBLIC, {}").format(
                    sql.Identifier(table_name), sql.Identifier(runtime_role)
                )
            )
        for table_name in tenant_tables:
            if table_name in {"vc_audit_events", "vc_company_notes", "vc_ic_decisions", "vc_artifacts", "vc_artifact_pages", "vc_memo_revisions", "vc_company_aliases"}:
                privileges = "SELECT, INSERT"
            elif table_name == "vc_company_chat_messages":
                privileges = "SELECT, INSERT"
            elif table_name == "vc_decision_scenarios":
                privileges = "SELECT, INSERT, UPDATE, DELETE"
            elif table_name == "vc_organization_exports":
                privileges = "SELECT, INSERT, UPDATE, DELETE"
            elif table_name == "vc_storage_reservations":
                privileges = "SELECT, INSERT, UPDATE"
            elif table_name == "vc_import_mappings":
                privileges = "SELECT, INSERT"
            elif table_name == "vc_company_tasks":
                privileges = "SELECT, INSERT, UPDATE"
            elif table_name == "vc_company_ratings":
                privileges = "SELECT, INSERT, UPDATE"
            elif table_name == "vc_watchlist_observations":
                privileges = "SELECT, INSERT, UPDATE"
            elif table_name == "vc_tracked_metrics":
                privileges = "SELECT, INSERT, UPDATE"
            elif table_name == "vc_organization_subscriptions":
                privileges = "SELECT, INSERT, UPDATE"
            elif table_name == "vc_subscription_upgrade_requests":
                privileges = "SELECT, INSERT"
            elif table_name == "vc_organization_sso_configs":
                privileges = "SELECT, INSERT, UPDATE, DELETE"
            elif table_name == "vc_metric_extraction_suggestions":
                privileges = "SELECT, INSERT, UPDATE"
            elif table_name == "vc_metric_observations":
                privileges = (
                    "SELECT, INSERT, UPDATE "
                    "(review_status, reviewed_by, reviewed_at, review_note, threshold_crossed, previous_value)"
                )
            else:
                privileges = "SELECT, INSERT, UPDATE, DELETE"
            connection.execute(
                sql.SQL("GRANT " + privileges + " ON TABLE {} TO {}").format(
                    sql.Identifier(table_name), sql.Identifier(runtime_role)
                )
            )
        connection.execute(
            sql.SQL("REVOKE ALL PRIVILEGES ON TABLE vc_subscription_plans FROM PUBLIC, {}").format(
                sql.Identifier(runtime_role)
            )
        )
        connection.execute(
            sql.SQL("GRANT SELECT ON TABLE vc_subscription_plans TO {}").format(
                sql.Identifier(runtime_role)
            )
        )
        connection.execute(
            sql.SQL("REVOKE ALL PRIVILEGES ON TABLE vc_semantic_embedding_reservations FROM PUBLIC, {}").format(
                sql.Identifier(runtime_role)
            )
        )
        for protected_table in (
            "vc_user_credentials",
            "vc_user_oauth_identities",
            "vc_auth_email_tokens",
            "vc_billing_webhook_events",
        ):
            connection.execute(
                sql.SQL("REVOKE ALL PRIVILEGES ON TABLE {} FROM PUBLIC, {}").format(
                    sql.Identifier(protected_table), sql.Identifier(runtime_role)
                )
            )
        connection.execute(
            sql.SQL("GRANT USAGE, SELECT ON SEQUENCE vc_job_events_cursor_seq TO {}").format(
                sql.Identifier(runtime_role)
            )
        )
        connection.execute("REVOKE ALL PRIVILEGES ON SEQUENCE vc_job_events_cursor_seq FROM PUBLIC")
        connection.execute(
            sql.SQL("GRANT EXECUTE ON FUNCTION vc_reserve_evaluation_usage(text, text, integer, text, bigint, numeric) TO {}").format(
                sql.Identifier(runtime_role)
            )
        )
        connection.execute(
            sql.SQL("GRANT EXECUTE ON FUNCTION vc_reserve_semantic_embedding_usage(text, text, numeric) TO {}").format(
                sql.Identifier(runtime_role)
            )
        )
        connection.execute(
            sql.SQL("GRANT EXECUTE ON FUNCTION vc_semantic_embedding_reservation_exists(text, text) TO {}").format(
                sql.Identifier(runtime_role)
            )
        )
        connection.execute(
            sql.SQL("GRANT EXECUTE ON FUNCTION vc_settle_semantic_embedding_usage(text, text, numeric, bigint, boolean) TO {}").format(
                sql.Identifier(runtime_role)
            )
        )
        connection.execute(
            sql.SQL("GRANT EXECUTE ON FUNCTION vc_semantic_embedding_usage_summary(text) TO {}").format(
                sql.Identifier(runtime_role)
            )
        )
        connection.execute(
            sql.SQL("GRANT EXECUTE ON FUNCTION vc_settle_evaluation_usage(text, text, integer, text, bigint, numeric, numeric, boolean, bigint, bigint, integer, integer) TO {}").format(
                sql.Identifier(runtime_role)
            )
        )
        connection.execute(
            sql.SQL("GRANT EXECUTE ON FUNCTION vc_settle_cancelled_evaluation_uncertain(text, text, integer) TO {}").format(
                sql.Identifier(runtime_role)
            )
        )
        connection.execute(
            sql.SQL("GRANT EXECUTE ON FUNCTION vc_reserve_artifact_storage(text, text, text, bigint, bigint, text) TO {}").format(
                sql.Identifier(runtime_role)
            )
        )
        for fn_signature in (
            "vc_lookup_user_credential(text)",
            "vc_create_auth_email_token(text, text, text, text, timestamptz)",
            "vc_consume_auth_email_token(text, text)",
            "vc_create_registration_token(text, text, text, text, text, text, text, text, timestamptz)",
            "vc_consume_registration_token(text, text)",
            "vc_lookup_oauth_identity(text, text)",
            "vc_create_self_serve_organization(text, text, text, text, text, text, text, integer)",
            "vc_list_worker_candidate_organizations(integer)",
            "vc_apply_subscription_billing_event(text, text, text, text, text, text, text, text)",
            "vc_plan_limits(text)",
            "vc_ai_spend_this_month(text)",
            "vc_require_evaluation_allowance(text)",
            "vc_require_free_seat(text, text, text)",
            "vc_auth_email_allowance(text, integer, integer)",
        ):
            connection.execute(
                sql.SQL("GRANT EXECUTE ON FUNCTION " + fn_signature + " TO {}").format(
                    sql.Identifier(runtime_role)
                )
            )
    print("PostgreSQL migrations applied")


if __name__ == "__main__":
    main()

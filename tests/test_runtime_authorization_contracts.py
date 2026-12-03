from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_runtime_database_role_cannot_inherit_another_role():
    source = (ROOT / "scripts" / "migrate_postgres.py").read_text(encoding="utf-8")
    assert "FROM pg_auth_members" in source
    assert "must not inherit or be able to SET ROLE" in source


def test_runtime_and_migrator_resolve_extensions_from_protected_schema():
    database = (ROOT / "api" / "database.py").read_text(encoding="utf-8")
    migrator = (ROOT / "scripts" / "migrate_postgres.py").read_text(encoding="utf-8")
    assert "set_config('search_path', 'public, extensions, pg_temp', true)" in database
    assert 'sql.SQL("GRANT USAGE ON SCHEMA {} TO {}")' in migrator
    assert "SET search_path TO public, extensions, pg_temp" in migrator
    assert "must not have CREATE on the protected extensions schema" in migrator


def test_runtime_grants_are_reset_and_memo_revisions_are_append_only():
    source = (ROOT / "scripts" / "migrate_postgres.py").read_text(encoding="utf-8")
    assert 'REVOKE ALL PRIVILEGES ON TABLE {} FROM PUBLIC, {}' in source
    assert '"vc_storage_reservations", "vc_memo_revisions"' in source
    assert '"vc_organization_exports"' in source
    assert '"vc_artifact_pages", "vc_memo_revisions"' in source


def test_tenant_data_sequence_is_not_publicly_accessible():
    source = (ROOT / "scripts" / "migrate_postgres.py").read_text(encoding="utf-8")
    assert "REVOKE ALL PRIVILEGES ON SEQUENCE vc_job_events_cursor_seq FROM PUBLIC" in source


def test_runtime_role_cannot_create_database_or_objects_in_public_schema():
    source = (ROOT / "scripts" / "migrate_postgres.py").read_text(encoding="utf-8")
    assert "rolcreatedb OR rolcreaterole OR rolreplication" in source
    assert "REVOKE CREATE ON SCHEMA public FROM PUBLIC" in source
    assert "REVOKE CREATE ON DATABASE" in source


def test_organization_exports_preserve_forced_tenant_isolation_and_admin_audit_scope():
    migration = (ROOT / "migrations" / "postgres" / "0022_organization_exports.sql").read_text(encoding="utf-8")
    assert "ALTER TABLE vc_organization_exports ENABLE ROW LEVEL SECURITY" in migration
    assert "ALTER TABLE vc_organization_exports FORCE ROW LEVEL SECURITY" in migration
    assert "CREATE POLICY vc_audit_admin_read_policy ON vc_audit_events FOR SELECT" in migration
    assert "membership.role = 'admin'" in migration
    assert "organization_id = current_setting('app.organization_id', true)" in migration


def test_company_aliases_are_append_only_and_tenant_scoped():
    migration = (ROOT / "migrations" / "postgres" / "0026_company_aliases.sql").read_text(encoding="utf-8")
    grants = (ROOT / "scripts" / "migrate_postgres.py").read_text(encoding="utf-8")
    assert "ALTER TABLE vc_company_aliases ENABLE ROW LEVEL SECURITY" in migration
    assert "ALTER TABLE vc_company_aliases FORCE ROW LEVEL SECURITY" in migration
    assert "UNIQUE (organization_id, normalized_alias)" in migration
    assert '"vc_company_aliases"' in grants
    assert '"vc_company_aliases"}:' in grants
    assert "protected extensions schema" in grants


def test_decision_scenarios_preserve_forced_tenant_isolation_and_write_grants():
    migration = (ROOT / "migrations" / "postgres" / "0027_decision_scenarios.sql").read_text(encoding="utf-8")
    grants = (ROOT / "scripts" / "migrate_postgres.py").read_text(encoding="utf-8")
    assert "ALTER TABLE vc_decision_scenarios ENABLE ROW LEVEL SECURITY" in migration
    assert "ALTER TABLE vc_decision_scenarios FORCE ROW LEVEL SECURITY" in migration
    assert "current_setting('app.organization_id', true)" in migration
    assert '"vc_decision_scenarios"' in grants


def test_tracked_metric_observations_are_append_only_and_review_transitions_are_database_guarded():
    migration = (ROOT / "migrations" / "postgres" / "0033_immutable_metric_observations.sql").read_text(encoding="utf-8")
    grants = (ROOT / "scripts" / "migrate_postgres.py").read_text(encoding="utf-8")
    assert "CREATE TRIGGER vc_metric_observation_immutable_review" in migration
    assert "Submitted metric observation fields are immutable" in migration
    assert "Metric threshold crossing does not match accepted history" in migration
    assert "review_status, reviewed_by, reviewed_at, review_note, threshold_crossed, previous_value" in grants

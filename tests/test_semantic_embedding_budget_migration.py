from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations" / "postgres" / "0031_semantic_embedding_budgets.sql"


def _migration_text() -> str:
    return " ".join(MIGRATION.read_text(encoding="utf-8").lower().split())


def test_semantic_reservation_ledger_is_forced_tenant_scoped_and_private():
    sql = _migration_text()
    assert "create table if not exists vc_semantic_embedding_reservations" in sql
    assert "estimated_usd numeric(20,9)" in sql
    assert "settled_usd numeric(20,9)" in sql
    assert "actual_usd numeric(20,9)" in sql
    assert "alter table vc_semantic_embedding_reservations enable row level security" in sql
    assert "alter table vc_semantic_embedding_reservations force row level security" in sql
    assert "on vc_semantic_embedding_reservations (reserved_at)" in sql
    assert "on vc_semantic_embedding_reservations (organization_id, reserved_at)" in sql
    assert "organization_id = current_setting('app.organization_id', true)" in sql
    assert "revoke all privileges on table vc_semantic_embedding_reservations from public" in sql


def test_semantic_reservations_share_atomic_platform_and_organization_caps():
    sql = _migration_text()
    reserve = sql.split("create or replace function vc_reserve_semantic_embedding_usage", 1)[1]
    reserve = reserve.split("$$;", 1)[0]
    assert "security definer" in reserve
    assert "current_setting('app.organization_id', true) is distinct from p_organization_id" in reserve
    assert "from vc_platform_budget where id = 1 for update" in reserve
    assert "from vc_organization_budgets where organization_id = p_organization_id for update" in reserve
    assert "not platform_row.spending_enabled" in reserve
    assert "not organization_row.spending_enabled" in reserve
    assert "organization_budget_exists := found" in reserve
    assert reserve.index("if found then") < reserve.index("if not organization_budget_exists or not platform_row.spending_enabled")
    assert "platform_daily + p_estimated_usd > platform_row.daily_limit_usd" in reserve
    assert "organization_monthly + p_estimated_usd > organization_row.monthly_limit_usd" in reserve
    assert "platform_daily numeric(30,9)" in reserve


def test_evaluation_budget_gate_counts_embedding_reservations_too():
    sql = _migration_text()
    evaluation = sql.rsplit("create or replace function vc_reserve_evaluation_usage", 1)[1].split("$$;", 1)[0]
    assert evaluation.count("vc_semantic_embedding_reservations") == 4
    assert "from vc_platform_usage_reservations where reserved_at >= utc_day" in evaluation
    assert "from vc_usage_reservations where organization_id = p_organization_id and reserved_at >= utc_month" in evaluation
    assert "select * into platform_row from vc_platform_budget where id = 1 for update" in evaluation


def test_uncertain_embedding_settlement_holds_estimate_and_is_idempotent():
    sql = _migration_text()
    settle = sql.split("create or replace function vc_settle_semantic_embedding_usage", 1)[1]
    settle = settle.split("$$;", 1)[0]
    assert "when p_uncertain then reservation_row.estimated_usd" in settle
    assert "actual_usd = case when p_uncertain then null else p_actual_usd end" in settle
    assert "if reservation_row.settled_at is not null then return" in settle
    assert settle.index("from vc_platform_budget where id = 1 for update") < settle.index("from vc_organization_budgets")
    assert "from vc_organization_budgets where organization_id = p_organization_id for update" in settle
    assert "for update" in settle


def test_usage_summary_checks_tenant_context_and_counts_uncertain_estimate_as_settled():
    sql = _migration_text()
    summary = sql.split("create or replace function vc_semantic_embedding_usage_summary", 1)[1]
    summary = summary.split("$$;", 1)[0]
    assert "returns table(settled_usd numeric, reserved_usd numeric, uncertain_count bigint)" in summary
    assert "current_setting('app.organization_id', true) is distinct from p_organization_id" in summary
    assert "sum(reservation.settled_usd) filter (where reservation.settled_at is not null)" in summary
    assert "sum(reservation.estimated_usd) filter (where reservation.settled_at is null)" in summary
    assert "count(*) filter (where reservation.outcome_uncertain)" in summary
    assert "reservation.reserved_at >= now() - interval '30 days'" in summary
    assert "revoke all on function vc_semantic_embedding_usage_summary(text) from public" in sql


def test_latest_usage_summary_keeps_open_embedding_reservations_visible_after_30_days():
    migration = (ROOT / "migrations" / "postgres" / "0034_outstanding_provider_usage_summary.sql").read_text(encoding="utf-8").lower()
    summary = migration.split("create or replace function vc_semantic_embedding_usage_summary", 1)[1]
    summary = summary.split("$$;", 1)[0]
    summary = " ".join(summary.split())

    assert "sum(reservation.settled_usd) filter" in summary
    assert "reservation.reserved_at >= now() - interval '30 days'" in summary
    assert "sum(reservation.estimated_usd) filter ( where reservation.settled_at is null )" in summary
    assert summary.count("reservation.reserved_at >= now() - interval '30 days'") == 2


def test_existence_helper_only_discloses_own_tenant_reservation():
    sql = _migration_text()
    helper = sql.split("create or replace function vc_semantic_embedding_reservation_exists", 1)[1]
    helper = helper.split("$$;", 1)[0]
    assert "returns boolean" in helper
    assert "security definer" in helper
    assert "current_setting('app.organization_id', true) is distinct from p_organization_id" in helper
    assert "where reservation.organization_id = p_organization_id and reservation.id = p_reservation_id" in helper
    assert "revoke all on function vc_semantic_embedding_reservation_exists(text, text) from public" in sql


def test_migrator_revokes_table_access_and_grants_only_budget_functions():
    source = (ROOT / "scripts" / "migrate_postgres.py").read_text(encoding="utf-8")
    assert re.search(r"REVOKE ALL PRIVILEGES ON TABLE vc_semantic_embedding_reservations FROM PUBLIC, \{\}", source)
    assert "GRANT EXECUTE ON FUNCTION vc_reserve_semantic_embedding_usage(text, text, numeric) TO {}" in source
    assert "GRANT EXECUTE ON FUNCTION vc_semantic_embedding_reservation_exists(text, text) TO {}" in source
    assert "GRANT EXECUTE ON FUNCTION vc_settle_semantic_embedding_usage(text, text, numeric, bigint, boolean) TO {}" in source
    assert "GRANT EXECUTE ON FUNCTION vc_semantic_embedding_usage_summary(text) TO {}" in source

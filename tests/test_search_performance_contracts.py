from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_company_search_has_index_matching_tenant_cursor_order():
    migration = ROOT / "migrations" / "postgres" / "0024_company_search_order_index.sql"
    sql = migration.read_text(encoding="utf-8")
    normalized = " ".join(sql.lower().split())
    assert "on vc_companies (organization_id, updated_at desc, id desc)" in normalized

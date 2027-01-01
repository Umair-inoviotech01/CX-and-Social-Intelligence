from pathlib import Path

MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "supabase"
    / "migrations"
    / "009_alerts.sql"
)


def _sql() -> str:
    return MIGRATION.read_text(encoding="utf-8").lower()


def test_alerts_migration_exists() -> None:
    assert MIGRATION.is_file()


def test_alert_tables_are_org_scoped_with_rls() -> None:
    sql = _sql()
    for table in ("alert_rules", "alerts"):
        assert f"create table if not exists public.{table}" in sql
        block = sql.split(f"create table if not exists public.{table}", 1)[1].split(");", 1)[0]
        assert "org_id" in block
        assert f"alter table public.{table} enable row level security" in sql
        assert f"grant select, insert, update, delete on table public.{table} to service_role" in sql
    assert "new_matches" in sql
    assert "volume_spike" in sql
    assert "negative_share" in sql
    assert "unique (org_id, rule_id, fingerprint)" in sql
    assert "to anon" not in sql
    assert "to authenticated" not in sql
    assert "create policy" not in sql

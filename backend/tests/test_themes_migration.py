from pathlib import Path

MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "supabase"
    / "migrations"
    / "013_themes.sql"
)


def _sql() -> str:
    return MIGRATION.read_text(encoding="utf-8").lower()


def test_themes_migration_exists() -> None:
    assert MIGRATION.is_file()


def test_theme_tables_are_org_scoped_with_rls() -> None:
    sql = _sql()
    for table in ("themes", "mention_themes"):
        assert f"create table if not exists public.{table}" in sql
        block = sql.split(f"create table if not exists public.{table}", 1)[1].split(");", 1)[0]
        assert "org_id" in block
        assert f"alter table public.{table} enable row level security" in sql
        assert f"grant select, insert, update, delete on table public.{table} to service_role" in sql
        assert f"revoke all on table public.{table} from anon, authenticated" in sql
    for status in ("pending", "approved"):
        assert status in sql
    assert "renamed boolean not null default false" in sql
    assert "merged_into_id" in sql
    assert "to anon" not in sql
    assert "to authenticated" not in sql
    assert "create policy" not in sql

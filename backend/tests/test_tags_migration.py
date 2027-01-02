from pathlib import Path

MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "supabase"
    / "migrations"
    / "012_tags.sql"
)


def _sql() -> str:
    return MIGRATION.read_text(encoding="utf-8").lower()


def test_tags_migration_exists() -> None:
    assert MIGRATION.is_file()


def test_tag_tables_are_org_scoped_with_rls() -> None:
    sql = _sql()
    for table in ("tags", "tag_rules", "mention_tags"):
        assert f"create table if not exists public.{table}" in sql
        block = sql.split(f"create table if not exists public.{table}", 1)[1].split(");", 1)[0]
        assert "org_id" in block
        assert f"alter table public.{table} enable row level security" in sql
        assert f"grant select, insert, update, delete on table public.{table} to service_role" in sql
        assert f"revoke all on table public.{table} from anon, authenticated" in sql
    for tag_type in ("brand", "competitor", "product", "location", "theme", "cohort"):
        assert tag_type in sql
    for source in ("rule", "ai", "manual"):
        assert source in sql
    assert "removed boolean not null default false" in sql
    assert "to anon" not in sql
    assert "to authenticated" not in sql
    assert "create policy" not in sql

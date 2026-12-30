from pathlib import Path

MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "supabase"
    / "migrations"
    / "004_oauth_states.sql"
)


def test_oauth_states_table_has_rls_and_no_browser_grants() -> None:
    sql = MIGRATION.read_text(encoding="utf-8").lower()
    assert MIGRATION.is_file()
    assert "create table public.oauth_states" in sql
    assert "org_id bigint not null" in sql
    assert "alter table public.oauth_states enable row level security" in sql
    assert "grant select, insert, update, delete on table public.oauth_states to service_role" in sql
    assert "to anon" not in sql
    assert "to authenticated" not in sql

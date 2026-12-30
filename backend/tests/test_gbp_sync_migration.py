from pathlib import Path

MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "supabase"
    / "migrations"
    / "003_gbp_sync.sql"
)


def test_gbp_sync_migration_allows_gbp_sync_runs() -> None:
    sql = MIGRATION.read_text(encoding="utf-8").lower()
    assert MIGRATION.is_file()
    assert "alter column source_id drop not null" in sql
    assert "kind text not null default 'source'" in sql
    assert "kind in ('source', 'gbp')" in sql

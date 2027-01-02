from pathlib import Path

MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "supabase"
    / "migrations"
    / "010_mention_sources.sql"
)


def test_mention_sources_migration_adds_item_fields() -> None:
    sql = MIGRATION.read_text(encoding="utf-8").lower()
    assert MIGRATION.is_file()
    assert "add column if not exists item_type" in sql
    assert "add column if not exists media_links" in sql
    assert "post" in sql and "comment" in sql and "feedback" in sql and "blog" in sql
    assert "add column if not exists source_url" in sql


def test_author_url_migration_supports_attribution() -> None:
    path = MIGRATION.with_name("011_mention_author_url.sql")
    sql = path.read_text(encoding="utf-8").lower()
    assert path.is_file()
    assert "add column if not exists author_url" in sql

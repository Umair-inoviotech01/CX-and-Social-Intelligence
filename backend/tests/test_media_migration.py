from pathlib import Path

MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "supabase"
    / "migrations"
    / "005_media.sql"
)


def _sql() -> str:
    return MIGRATION.read_text(encoding="utf-8").lower()


def test_media_migration_exists() -> None:
    assert MIGRATION.is_file()


def test_media_tables_are_org_scoped_with_rls() -> None:
    sql = _sql()
    assert "create table public.media_assets" in sql
    assert "create table public.media_findings" in sql
    assets = sql.split("create table public.media_assets", 1)[1].split(");", 1)[0]
    findings = sql.split("create table public.media_findings", 1)[1].split(");", 1)[0]
    for column in ("org_id", "mention_id", "type", "storage_path", "status", "error"):
        assert column in assets
    for column in (
        "org_id",
        "asset_id",
        "kind",
        "text",
        "confidence",
        "box",
        "start_sec",
        "end_sec",
        "provider",
    ):
        assert column in findings
    assert "mention_id bigint references public.mentions" in sql
    assert "'image', 'video', 'audio'" in sql
    assert "'ocr', 'logo', 'object', 'transcript'" in sql
    assert "alter table public.media_assets enable row level security" in sql
    assert "alter table public.media_findings enable row level security" in sql
    assert "grant select, insert, update, delete on table public.media_assets to service_role" in sql
    assert "grant select, insert, update, delete on table public.media_findings to service_role" in sql
    assert "to anon" not in sql
    assert "to authenticated" not in sql
    assert "create policy" not in sql


def test_media_bucket_is_private() -> None:
    sql = _sql()
    assert "insert into storage.buckets" in sql
    assert "'media-assets'" in sql
    assert "false" in sql

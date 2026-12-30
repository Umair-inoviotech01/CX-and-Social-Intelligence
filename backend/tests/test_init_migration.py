from pathlib import Path

MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "supabase"
    / "migrations"
    / "001_init.sql"
)

REQUIRED_TABLES = (
    "organizations",
    "memberships",
    "audit_logs",
    "oauth_connections",
    "webhook_events",
    "sources",
    "mentions",
    "sync_runs",
)

ORG_SCOPED_TABLES = (
    "memberships",
    "audit_logs",
    "oauth_connections",
    "webhook_events",
    "sources",
    "mentions",
    "sync_runs",
)


def _sql() -> str:
    return MIGRATION.read_text(encoding="utf-8").lower()


def _table_block(sql: str, table: str) -> str:
    block = sql.split(f"create table public.{table}", 1)[1]
    return block.split(");", 1)[0]


def test_init_migration_exists() -> None:
    assert MIGRATION.is_file()


def test_init_migration_enables_pgmq_jobs_queue() -> None:
    sql = _sql()
    assert "create extension if not exists pgmq" in sql
    assert "pgmq.create('jobs')" in sql


def test_init_migration_creates_required_tables() -> None:
    sql = _sql()
    for table in REQUIRED_TABLES:
        assert f"create table public.{table}" in sql


def test_memberships_restrict_roles() -> None:
    sql = _sql()
    for role in ("admin", "manager", "agent", "viewer"):
        assert f"'{role}'" in sql
    assert "memberships_role_check" in sql


def test_oauth_connections_store_encrypted_token() -> None:
    sql = _sql()
    assert "encrypted_token text not null" in sql


def test_webhook_events_unique_provider_event_id() -> None:
    sql = _sql()
    assert "unique (provider, event_id)" in sql


def test_sources_include_org_type_query_cursor() -> None:
    sql = _sql()
    sources_block = _table_block(sql, "sources")
    for column in ("org_id", "type", "query", "cursor"):
        assert column in sources_block


def test_mentions_full_text_and_uniqueness() -> None:
    sql = _sql()
    assert "search_vector tsvector generated always as" in sql
    assert "using gin (search_vector)" in sql
    assert "unique (org_id, source_id, external_id)" in sql
    for column in (
        "org_id",
        "source_id",
        "external_id",
        "author",
        "body",
        "published_at",
        "url",
    ):
        assert column in sql


def test_sync_runs_include_required_columns() -> None:
    sql = _sql()
    sync_block = _table_block(sql, "sync_runs")
    for column in (
        "source_id",
        "status",
        "fetched",
        "inserted",
        "error",
        "started_at",
        "finished_at",
    ):
        assert column in sync_block


def test_business_tables_include_org_id() -> None:
    sql = _sql()
    for table in ORG_SCOPED_TABLES:
        assert "org_id" in _table_block(sql, table)


def test_rls_enabled_on_every_table_without_browser_policies() -> None:
    sql = _sql()
    for table in REQUIRED_TABLES:
        assert f"alter table public.{table} enable row level security" in sql
    assert "alter table pgmq.q_jobs enable row level security" in sql
    assert "alter table pgmq.a_jobs enable row level security" in sql
    assert "create policy" not in sql
    assert "to anon" not in sql
    assert "to authenticated" not in sql

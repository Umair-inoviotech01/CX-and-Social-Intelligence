from pathlib import Path

MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "supabase"
    / "migrations"
    / "002_gbp.sql"
)

REQUIRED_TABLES = (
    "locations",
    "master_listings",
    "reviews",
    "review_replies",
    "daily_metrics",
    "listing_changes",
    "rank_keywords",
    "rank_results",
)


def _sql() -> str:
    return MIGRATION.read_text(encoding="utf-8").lower()


def _table_block(sql: str, table: str) -> str:
    block = sql.split(f"create table public.{table}", 1)[1]
    return block.split(");", 1)[0]


def test_gbp_migration_exists() -> None:
    assert MIGRATION.is_file()


def test_gbp_migration_creates_required_tables() -> None:
    sql = _sql()
    for table in REQUIRED_TABLES:
        assert f"create table public.{table}" in sql


def test_gbp_tables_include_org_id_and_rls() -> None:
    sql = _sql()
    for table in REQUIRED_TABLES:
        assert "org_id" in _table_block(sql, table)
        assert f"alter table public.{table} enable row level security" in sql
        assert f"revoke all on table public.{table} from anon, authenticated" in sql
    assert "create policy" not in sql
    assert "to anon" not in sql
    assert "to authenticated" not in sql


def test_locations_unique_google_name_per_org() -> None:
    sql = _sql()
    block = _table_block(sql, "locations")
    assert "unique (org_id, google_name)" in sql
    for column in (
        "google_name",
        "parent_id",
        "level",
        "title",
        "address",
        "phone",
        "website",
        "hours",
        "category",
        "description",
        "lat",
        "lng",
        "verified",
    ):
        assert column in block
    for level in ("brand", "region", "store"):
        assert f"'{level}'" in sql


def test_reviews_and_metrics_constraints() -> None:
    sql = _sql()
    assert "unique (org_id, google_name)" in _table_block(sql, "reviews") or (
        "reviews_org_google_name_unique unique (org_id, google_name)" in sql
    )
    assert "unique (location_id, date, metric)" in sql
    for state in ("pending", "approved", "rejected", "failed"):
        assert f"'{state}'" in sql
    for status in ("draft", "pending", "approved", "rejected", "published", "failed"):
        assert f"'{status}'" in sql

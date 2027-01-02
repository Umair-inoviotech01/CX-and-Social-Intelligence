from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, RedirectResponse
from pydantic import BaseModel, Field

from app.audit import audit
from app.auth import AuthContext, AuthUser, get_current_user, list_memberships, require
from app.config import get_settings
from app.media import (
    create_media_asset,
    get_media_asset,
    list_media_assets,
    read_upload,
    review_media_finding,
)
from app.csv_import import import_mentions_csv
from app.media_ingest import ingest_source_media
from app.media_logos import create_media_logo, list_logo_matches, list_media_logos, read_logo_upload
from app.alerts import (
    create_alert_rule,
    evaluate_org_alerts,
    list_alert_rules,
    list_alerts,
    mark_alert_read,
)
from app.listening import (
    list_listening_queries,
    list_query_matches,
    preview_listening_query,
    refresh_query_matches,
    save_listening_query,
)
from app.mentions import search_mentions
from app.reputation import build_reputation
from app.sentiment import score_fake_samples
from app.sentiment_store import correct_mention_sentiment
from app.tags import (
    apply_org_tag_rules,
    assign_mention_tag,
    create_tag,
    create_tag_rule,
    delete_mention_tag,
    delete_tag,
    delete_tag_rule,
    enqueue_org_tag_rules,
    get_tag,
    list_mention_tags,
    list_tag_rules,
    list_tags,
    seed_sample_tags,
    update_mention_tag,
    update_tag,
    update_tag_rule,
)
from app.cohorts import compare_cohorts, compare_cohorts_csv, list_cohort_options
from app.theme_store import (
    enqueue_org_theme_extract,
    extract_org_themes,
    list_themes,
    update_theme,
)
from app.themes import extract_fake_theme_samples
from app.trends import build_trends
from app.org_scope import OrgScopeError, filter_by_org_id
from app.gbp.changes import (
    approve_listing_change,
    list_listing_changes,
    preview_listing_change,
    reject_listing_change,
    submit_listing_change,
)
from app.gbp.listings import (
    create_listing_change_draft,
    get_listing_comparison,
    list_master_listings,
    update_master_listing,
)
from app.gbp.hierarchy import list_location_tree
from app.gbp.oauth import create_authorization_url, exchange_authorization_code
from app.gbp.sync import (
    create_review_reply,
    get_gbp_sync_status,
    list_locations,
    list_metrics,
    list_reviews,
    start_gbp_sync,
)
from app.ranks.service import (
    check_location_ranks,
    create_rank_keyword,
    import_rank_csv,
    list_rank_keywords,
    list_rank_results,
)
from app.reports import build_location_reports, reports_csv
from app.sync import create_source, start_sync, sync_health
from app.webhooks import parse_event, store_and_queue_event, verify_signature

app = FastAPI(title="Sentiment Analysis API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:15173",
        "http://localhost:15173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory sample rows used only to demonstrate org-scoped business queries.
_BUSINESS_ROWS = [
    {"id": "1", "org_id": "1", "label": "alpha"},
    {"id": "2", "org_id": "2", "label": "beta"},
]


class SourceCreate(BaseModel):
    type: str = Field(min_length=1)
    query: str = Field(min_length=1)


class ReviewReplyCreate(BaseModel):
    text: str = Field(min_length=1)


class MasterListingUpdate(BaseModel):
    title: str = Field(min_length=1)
    address: str | None = None
    phone: str | None = None
    website: str | None = None
    hours: dict[str, object] = Field(default_factory=dict)
    category: str | None = None
    description: str | None = None
    lat: float | None = None
    lng: float | None = None


class ListingChangeCreate(BaseModel):
    fields: list[str] = Field(min_length=1)


class RankKeywordCreate(BaseModel):
    location_id: int
    keyword: str = Field(min_length=1)


class RankCheckRequest(BaseModel):
    location_id: int


class RankCsvImport(BaseModel):
    location_id: int
    csv: str = Field(min_length=1)


class ListeningQueryPreview(BaseModel):
    query_text: str = Field(min_length=1)


class ListeningQuerySave(BaseModel):
    name: str = Field(min_length=1)
    query_text: str = Field(min_length=1)


class SentimentCorrection(BaseModel):
    label: str = Field(min_length=1)
    topic: str | None = None


class AlertRuleCreate(BaseModel):
    name: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    query_id: int | None = None
    threshold: float | None = None
    min_count: int = Field(default=1, ge=1)


class TagCreate(BaseModel):
    name: str = Field(min_length=1)
    type: str = Field(min_length=1)


class TagUpdate(BaseModel):
    name: str | None = None
    type: str | None = None


class TagRuleCreate(BaseModel):
    tag_id: int
    keywords: str = Field(min_length=1)


class TagRuleUpdate(BaseModel):
    keywords: str = Field(min_length=1)


class MentionTagCreate(BaseModel):
    mention_id: int
    tag_id: int
    source: str = "manual"


class MentionTagUpdate(BaseModel):
    removed: bool | None = None
    source: str | None = None


class ThemeUpdate(BaseModel):
    name: str | None = None
    status: str | None = None


class CohortSpec(BaseModel):
    kind: str
    tag_id: int | None = None
    source: str | None = None
    date_from: str | None = Field(default=None, alias="from")
    date_to: str | None = Field(default=None, alias="to")
    label: str | None = None

    model_config = {"populate_by_name": True}


class CohortCompareRequest(BaseModel):
    cohorts: list[CohortSpec]


@app.get("/health")
def health() -> dict[str, object]:
    settings = get_settings()
    return {
        "status": "ok",
        "config": settings.public_status(),
    }


@app.get("/api/me")
def read_me(user: AuthUser = Depends(get_current_user)) -> dict[str, object]:
    memberships = list_memberships(user.id)
    return {
        "user": {"id": user.id, "email": user.email},
        "memberships": memberships,
    }


@app.get("/api/records")
def list_records(auth: AuthContext = Depends(require())) -> dict[str, object]:
    try:
        records = filter_by_org_id(_BUSINESS_ROWS, auth.org_id)
    except OrgScopeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    audit(
        auth.org_id,
        auth.user.id,
        "records.list",
        {"type": "records", "id": auth.org_id},
    )
    return {"org_id": auth.org_id, "role": auth.role, "records": records}


@app.post("/sources")
def post_source(
    body: SourceCreate,
    auth: AuthContext = Depends(require("admin", "manager")),
) -> dict[str, object]:
    source = create_source(org_id=auth.org_id, source_type=body.type, query=body.query)
    audit(
        auth.org_id,
        auth.user.id,
        "source.create",
        {"type": "source", "id": source["id"]},
    )
    return source


@app.post("/sources/{source_id}/sync")
def post_source_sync(
    source_id: int,
    auth: AuthContext = Depends(require("admin", "manager")),
) -> dict[str, object]:
    sync_run = start_sync(org_id=auth.org_id, source_id=source_id)
    audit(
        auth.org_id,
        auth.user.id,
        "source.sync",
        {"type": "source", "id": source_id, "sync_run_id": sync_run["id"]},
    )
    return sync_run


@app.get("/sync/health")
def get_sync_health(auth: AuthContext = Depends(require())) -> dict[str, object]:
    return sync_health(org_id=auth.org_id)


@app.post("/webhooks/{provider}")
async def post_webhook(
    provider: str,
    request: Request,
    x_webhook_signature: str | None = Header(default=None, alias="X-Webhook-Signature"),
) -> dict[str, object]:
    raw_body = await request.body()
    verify_signature(raw_body, x_webhook_signature)
    event = parse_event(raw_body)
    return store_and_queue_event(
        provider=provider,
        event_id=event["event_id"],
        org_id=event["org_id"],
        payload=event["payload"],
    )


@app.post("/oauth/google/start")
def post_google_oauth_start(
    auth: AuthContext = Depends(require("admin", "manager")),
) -> dict[str, object]:
    started = create_authorization_url(org_id=auth.org_id, user_id=auth.user.id)
    audit(
        auth.org_id,
        auth.user.id,
        "oauth.google_start",
        {"type": "oauth", "id": "google"},
    )
    return started


@app.get("/oauth/google/callback")
def get_google_oauth_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
) -> RedirectResponse:
    settings = get_settings()
    success_url = settings.google_oauth_success_url or "http://127.0.0.1:15173/"
    separator = "&" if "?" in success_url else "?"
    if error:
        exchange_authorization_code(code="", state=state or "", denied=True)
        return RedirectResponse(f"{success_url}{separator}gbp=denied", status_code=302)
    exchange_authorization_code(code=code or "", state=state or "")
    return RedirectResponse(f"{success_url}{separator}gbp=connected", status_code=302)


@app.post("/gbp/sync")
def post_gbp_sync(
    auth: AuthContext = Depends(require("admin", "manager")),
) -> dict[str, object]:
    sync_run = start_gbp_sync(org_id=auth.org_id)
    audit(
        auth.org_id,
        auth.user.id,
        "gbp.sync",
        {"type": "gbp", "id": sync_run["id"]},
    )
    return sync_run


@app.get("/locations")
def get_locations(auth: AuthContext = Depends(require())) -> dict[str, object]:
    return list_locations(org_id=auth.org_id)


@app.get("/locations/tree")
def get_location_tree(auth: AuthContext = Depends(require())) -> dict[str, object]:
    return list_location_tree(org_id=auth.org_id)


@app.get("/reviews")
def get_reviews(
    auth: AuthContext = Depends(require()),
    location: int | None = Query(default=None),
    rating: int | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
) -> dict[str, object]:
    return list_reviews(
        org_id=auth.org_id,
        location_id=location,
        rating=rating,
        status=status,
        page=page,
    )


@app.get("/metrics")
def get_metrics(
    auth: AuthContext = Depends(require()),
    location: int | None = Query(default=None),
    from_: str | None = Query(default=None, alias="from"),
    to: str | None = Query(default=None),
) -> dict[str, object]:
    return list_metrics(
        org_id=auth.org_id,
        location_id=location,
        date_from=from_,
        date_to=to,
    )


@app.get("/gbp/status")
def get_gbp_status(auth: AuthContext = Depends(require())) -> dict[str, object]:
    return get_gbp_sync_status(org_id=auth.org_id)


@app.post("/reviews/{review_id}/reply")
def post_review_reply(
    review_id: int,
    body: ReviewReplyCreate,
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    reply = create_review_reply(
        org_id=auth.org_id,
        review_id=review_id,
        user_id=auth.user.id,
        text=body.text,
    )
    audit(
        auth.org_id,
        auth.user.id,
        "review.reply",
        {"type": "review", "id": review_id, "reply_id": reply["id"]},
    )
    return reply


@app.get("/listing-changes")
def get_listing_changes(
    auth: AuthContext = Depends(require()),
    status: str | None = Query(default=None),
) -> dict[str, object]:
    return list_listing_changes(org_id=auth.org_id, status=status)


@app.get("/listing-changes/{change_id}/preview")
def get_listing_change_preview(
    change_id: int,
    auth: AuthContext = Depends(require()),
) -> dict[str, object]:
    return preview_listing_change(org_id=auth.org_id, change_id=change_id)


@app.post("/listing-changes/{change_id}/submit")
def post_listing_change_submit(
    change_id: int,
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    change = submit_listing_change(org_id=auth.org_id, change_id=change_id)
    audit(
        auth.org_id,
        auth.user.id,
        "listing.change_submit",
        {"type": "listing_change", "id": change_id},
    )
    return change


@app.post("/listing-changes/{change_id}/approve")
def post_listing_change_approve(
    change_id: int,
    auth: AuthContext = Depends(require("admin", "manager")),
) -> dict[str, object]:
    change = approve_listing_change(
        org_id=auth.org_id,
        change_id=change_id,
        user_id=auth.user.id,
    )
    audit(
        auth.org_id,
        auth.user.id,
        "listing.change_approve",
        {"type": "listing_change", "id": change_id},
    )
    return change


@app.post("/listing-changes/{change_id}/reject")
def post_listing_change_reject(
    change_id: int,
    auth: AuthContext = Depends(require("admin", "manager")),
) -> dict[str, object]:
    change = reject_listing_change(
        org_id=auth.org_id,
        change_id=change_id,
        user_id=auth.user.id,
    )
    audit(
        auth.org_id,
        auth.user.id,
        "listing.change_reject",
        {"type": "listing_change", "id": change_id},
    )
    return change


@app.get("/listings")
def get_listings(auth: AuthContext = Depends(require())) -> dict[str, object]:
    return list_master_listings(org_id=auth.org_id)


@app.get("/listings/{location_id}")
def get_listing(
    location_id: int,
    auth: AuthContext = Depends(require()),
) -> dict[str, object]:
    return get_listing_comparison(org_id=auth.org_id, location_id=location_id)


@app.put("/listings/{location_id}/master")
def put_master_listing(
    location_id: int,
    body: MasterListingUpdate,
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    listing = update_master_listing(
        org_id=auth.org_id,
        location_id=location_id,
        payload=body.model_dump(),
    )
    audit(
        auth.org_id,
        auth.user.id,
        "listing.master_update",
        {"type": "location", "id": location_id, "master_id": listing["id"]},
    )
    return listing


@app.post("/listings/{location_id}/changes")
def post_listing_change(
    location_id: int,
    body: ListingChangeCreate,
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    change = create_listing_change_draft(
        org_id=auth.org_id,
        location_id=location_id,
        user_id=auth.user.id,
        fields=body.fields,
    )
    audit(
        auth.org_id,
        auth.user.id,
        "listing.change_draft",
        {"type": "listing_change", "id": change["id"], "location_id": location_id},
    )
    return change


@app.get("/rank-keywords")
def get_rank_keywords(
    auth: AuthContext = Depends(require()),
    location: int | None = Query(default=None),
) -> dict[str, object]:
    return list_rank_keywords(org_id=auth.org_id, location_id=location)


@app.post("/rank-keywords")
def post_rank_keyword(
    body: RankKeywordCreate,
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    keyword = create_rank_keyword(
        org_id=auth.org_id,
        location_id=body.location_id,
        keyword=body.keyword,
    )
    audit(
        auth.org_id,
        auth.user.id,
        "rank.keyword_create",
        {"type": "rank_keyword", "id": keyword["id"], "location_id": body.location_id},
    )
    return keyword


@app.get("/ranks")
def get_ranks(
    auth: AuthContext = Depends(require()),
    location: int | None = Query(default=None),
) -> dict[str, object]:
    return list_rank_results(org_id=auth.org_id, location_id=location)


@app.post("/ranks/check")
def post_rank_check(
    body: RankCheckRequest,
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    payload = check_location_ranks(org_id=auth.org_id, location_id=body.location_id)
    audit(
        auth.org_id,
        auth.user.id,
        "rank.check",
        {
            "type": "location",
            "id": body.location_id,
            "inserted": payload.get("inserted"),
            "source": payload.get("source"),
        },
    )
    return payload


@app.post("/ranks/import")
def post_rank_import(
    body: RankCsvImport,
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    payload = import_rank_csv(
        org_id=auth.org_id,
        location_id=body.location_id,
        csv_text=body.csv,
    )
    audit(
        auth.org_id,
        auth.user.id,
        "rank.import",
        {
            "type": "location",
            "id": body.location_id,
            "inserted": payload.get("inserted"),
        },
    )
    return payload


@app.get("/reports")
def get_reports(
    auth: AuthContext = Depends(require()),
    from_: str | None = Query(default=None, alias="from"),
    to: str | None = Query(default=None),
) -> dict[str, object]:
    return build_location_reports(org_id=auth.org_id, date_from=from_, date_to=to)


@app.get("/reports.csv")
def get_reports_csv(
    auth: AuthContext = Depends(require()),
    from_: str | None = Query(default=None, alias="from"),
    to: str | None = Query(default=None),
) -> PlainTextResponse:
    payload = build_location_reports(org_id=auth.org_id, date_from=from_, date_to=to)
    return PlainTextResponse(
        reports_csv(payload),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=location-reports.csv"},
    )


@app.post("/media")
async def post_media(
    media_type: str = Form(alias="type"),
    mention_id: int | None = Form(default=None),
    file: UploadFile = File(),
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    data, content_type, extension = await read_upload(file, media_type)
    asset = create_media_asset(
        org_id=auth.org_id,
        media_type=media_type,
        data=data,
        content_type=content_type,
        extension=extension,
        mention_id=mention_id,
    )
    audit(
        auth.org_id,
        auth.user.id,
        "media.upload",
        {"type": "media_asset", "id": asset["id"], "media_type": asset["type"]},
    )
    return asset


@app.get("/media")
def get_media_list(auth: AuthContext = Depends(require())) -> dict[str, object]:
    return list_media_assets(org_id=auth.org_id)


@app.post("/media/logos")
async def post_media_logo(
    name: str = Form(),
    file: UploadFile = File(),
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    data, content_type, extension = await read_logo_upload(file)
    logo = create_media_logo(
        org_id=auth.org_id,
        name=name,
        data=data,
        content_type=content_type,
        extension=extension,
    )
    audit(
        auth.org_id,
        auth.user.id,
        "media.logo.upload",
        {"type": "media_logo", "id": logo["id"]},
    )
    return logo


@app.get("/media/logos")
def get_media_logos(auth: AuthContext = Depends(require())) -> dict[str, object]:
    return list_media_logos(org_id=auth.org_id)


@app.get("/media/logo-matches")
def get_media_logo_matches(
    auth: AuthContext = Depends(require()),
    logo_id: int | None = Query(default=None),
) -> dict[str, object]:
    return list_logo_matches(org_id=auth.org_id, logo_id=logo_id)


@app.get("/media/{asset_id}")
def get_media_detail(
    asset_id: int,
    auth: AuthContext = Depends(require()),
) -> dict[str, object]:
    return get_media_asset(org_id=auth.org_id, asset_id=asset_id)


class FindingReviewRequest(BaseModel):
    review_status: str = Field(min_length=1)


@app.post("/media/{asset_id}/findings/{finding_id}/review")
def post_media_finding_review(
    asset_id: int,
    finding_id: int,
    body: FindingReviewRequest,
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    finding = review_media_finding(
        org_id=auth.org_id,
        asset_id=asset_id,
        finding_id=finding_id,
        review_status=body.review_status,
    )
    audit(
        auth.org_id,
        auth.user.id,
        f"media.finding.{finding['review_status']}",
        {
            "type": "media_finding",
            "id": finding["id"],
            "asset_id": asset_id,
            "review_status": finding["review_status"],
        },
    )
    return finding


@app.get("/mentions")
def get_mentions(
    auth: AuthContext = Depends(require()),
    q: str | None = Query(default=None),
    from_: str | None = Query(default=None, alias="from"),
    to: str | None = Query(default=None),
    source: str | None = Query(default=None),
    item_type: str | None = Query(default=None, alias="type"),
    tag_id: int | None = Query(default=None),
    page: int = Query(default=1, ge=1),
) -> dict[str, object]:
    return search_mentions(
        org_id=auth.org_id,
        q=q,
        date_from=from_,
        date_to=to,
        source=source,
        item_type=item_type,
        tag_id=tag_id,
        page=page,
    )


@app.post("/mentions/import")
async def post_mentions_import(
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
    file: UploadFile = File(...),
) -> dict[str, object]:
    raw = await file.read()
    result = import_mentions_csv(
        org_id=auth.org_id,
        filename=file.filename or "import.csv",
        raw=raw,
    )
    from app.alerts import evaluate_org_alerts
    from app.listening import refresh_org_query_matches
    from app.sentiment_store import rescore_mock_mentions, score_missing_mentions

    score_missing_mentions(org_id=auth.org_id)
    rescore_mock_mentions(org_id=auth.org_id)
    refresh_org_query_matches(org_id=auth.org_id)
    apply_org_tag_rules(org_id=auth.org_id)
    extract_org_themes(org_id=auth.org_id)
    evaluate_org_alerts(org_id=auth.org_id)
    ingest_source_media(
        org_id=auth.org_id,
        source_id=int(result["source_id"]),
        source_type="csv",
        items=list(result.get("items") or []),
    )
    result.pop("items", None)
    audit(
        auth.org_id,
        auth.user.id,
        "mentions.import",
        {"type": "source", "id": result["source_id"]},
    )
    return result


@app.post("/listening-queries/preview")
def post_listening_query_preview(
    body: ListeningQueryPreview,
    auth: AuthContext = Depends(require()),
) -> dict[str, object]:
    return preview_listening_query(org_id=auth.org_id, query_text=body.query_text)


@app.get("/listening-queries")
def get_listening_queries(
    auth: AuthContext = Depends(require()),
) -> dict[str, object]:
    return list_listening_queries(org_id=auth.org_id)


@app.post("/listening-queries")
def post_listening_query(
    body: ListeningQuerySave,
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    saved = save_listening_query(
        org_id=auth.org_id,
        name=body.name,
        query_text=body.query_text,
    )
    audit(
        auth.org_id,
        auth.user.id,
        "listening_query.saved",
        {"type": "listening_query", "id": saved["id"], "name": saved["name"]},
    )
    return saved


@app.post("/listening-queries/{query_id}/refresh")
def post_listening_query_refresh(
    query_id: int,
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    count = refresh_query_matches(org_id=auth.org_id, query_id=query_id)
    return {"org_id": auth.org_id, "query_id": query_id, "match_count": count}


@app.get("/listening-queries/{query_id}/matches")
def get_listening_query_matches(
    query_id: int,
    auth: AuthContext = Depends(require()),
) -> dict[str, object]:
    return list_query_matches(org_id=auth.org_id, query_id=query_id)


@app.post("/mentions/{mention_id}/sentiment")
def post_mention_sentiment(
    mention_id: int,
    body: SentimentCorrection,
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    mention = correct_mention_sentiment(
        org_id=auth.org_id,
        mention_id=mention_id,
        label=body.label,
        topic=body.topic,
    )
    audit(
        auth.org_id,
        auth.user.id,
        "mention.sentiment.corrected",
        {
            "type": "mention",
            "id": mention["id"],
            "label": mention["sentiment_label"],
        },
    )
    return mention


@app.get("/sentiment/trends")
def get_sentiment_trends(
    auth: AuthContext = Depends(require()),
    from_: str | None = Query(default=None, alias="from"),
    to: str | None = Query(default=None),
    source_id: int | None = Query(default=None),
    query_id: int | None = Query(default=None),
    item_type: str | None = Query(default=None, alias="type"),
) -> dict[str, object]:
    return build_trends(
        org_id=auth.org_id,
        date_from=from_,
        date_to=to,
        source_id=source_id,
        query_id=query_id,
        item_type=item_type,
    )


@app.get("/sentiment/samples")
def get_sentiment_samples(
    auth: AuthContext = Depends(require("admin", "manager")),
) -> dict[str, object]:
    return {"org_id": auth.org_id, "samples": score_fake_samples()}


@app.get("/sentiment/reputation")
def get_sentiment_reputation(
    auth: AuthContext = Depends(require()),
    query_id: int | None = Query(default=None),
) -> dict[str, object]:
    return build_reputation(org_id=auth.org_id, query_id=query_id)


@app.get("/alert-rules")
def get_alert_rules(
    auth: AuthContext = Depends(require()),
) -> dict[str, object]:
    return list_alert_rules(org_id=auth.org_id)


@app.post("/alert-rules")
def post_alert_rule(
    body: AlertRuleCreate,
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    rule = create_alert_rule(
        org_id=auth.org_id,
        name=body.name,
        kind=body.kind,
        query_id=body.query_id,
        threshold=body.threshold,
        min_count=body.min_count,
    )
    audit(
        auth.org_id,
        auth.user.id,
        "alert_rule.created",
        {"type": "alert_rule", "id": rule["id"], "kind": rule["kind"]},
    )
    return rule


@app.get("/alerts")
def get_alerts(
    auth: AuthContext = Depends(require()),
) -> dict[str, object]:
    return list_alerts(org_id=auth.org_id)


@app.post("/alerts/evaluate")
def post_alerts_evaluate(
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    result = evaluate_org_alerts(org_id=auth.org_id)
    audit(
        auth.org_id,
        auth.user.id,
        "alerts.evaluated",
        {"type": "alerts", "created": result["created"]},
    )
    return result


@app.post("/alerts/{alert_id}/read")
def post_alert_read(
    alert_id: int,
    auth: AuthContext = Depends(require()),
) -> dict[str, object]:
    return mark_alert_read(org_id=auth.org_id, alert_id=alert_id)


@app.get("/tags")
def get_tags(auth: AuthContext = Depends(require())) -> dict[str, object]:
    return list_tags(org_id=auth.org_id)


@app.post("/tags")
def post_tag(
    body: TagCreate,
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    tag = create_tag(org_id=auth.org_id, name=body.name, tag_type=body.type)
    audit(auth.org_id, auth.user.id, "tag.created", {"type": "tag", "id": tag["id"]})
    return tag


@app.post("/tags/seed-samples")
def post_tag_seed_samples(
    auth: AuthContext = Depends(require("admin", "manager")),
) -> dict[str, object]:
    payload = seed_sample_tags(org_id=auth.org_id)
    enqueue_org_tag_rules(org_id=auth.org_id)
    audit(
        auth.org_id,
        auth.user.id,
        "tag.samples_seeded",
        {"type": "tags", "created": payload["created"]},
    )
    return payload


@app.post("/tags/apply-rules")
def post_tag_apply_rules(
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    msg_id = enqueue_org_tag_rules(org_id=auth.org_id)
    audit(
        auth.org_id,
        auth.user.id,
        "tag.rules_queued",
        {"type": "tags", "msg_id": msg_id},
    )
    return {"org_id": auth.org_id, "queued": True, "msg_id": msg_id}


@app.get("/tags/{tag_id}")
def get_tag_detail(
    tag_id: int,
    auth: AuthContext = Depends(require()),
) -> dict[str, object]:
    return get_tag(org_id=auth.org_id, tag_id=tag_id)


@app.patch("/tags/{tag_id}")
def patch_tag(
    tag_id: int,
    body: TagUpdate,
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    tag = update_tag(
        org_id=auth.org_id,
        tag_id=tag_id,
        name=body.name,
        tag_type=body.type,
    )
    audit(auth.org_id, auth.user.id, "tag.updated", {"type": "tag", "id": tag["id"]})
    return tag


@app.delete("/tags/{tag_id}")
def remove_tag(
    tag_id: int,
    auth: AuthContext = Depends(require("admin", "manager")),
) -> dict[str, object]:
    payload = delete_tag(org_id=auth.org_id, tag_id=tag_id)
    audit(auth.org_id, auth.user.id, "tag.deleted", {"type": "tag", "id": tag_id})
    return payload


@app.get("/tag-rules")
def get_tag_rules(
    auth: AuthContext = Depends(require()),
    tag_id: int | None = Query(default=None),
) -> dict[str, object]:
    return list_tag_rules(org_id=auth.org_id, tag_id=tag_id)


@app.post("/tag-rules")
def post_tag_rule(
    body: TagRuleCreate,
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    rule = create_tag_rule(org_id=auth.org_id, tag_id=body.tag_id, keywords=body.keywords)
    enqueue_org_tag_rules(org_id=auth.org_id)
    audit(
        auth.org_id,
        auth.user.id,
        "tag_rule.created",
        {"type": "tag_rule", "id": rule["id"]},
    )
    return rule


@app.patch("/tag-rules/{rule_id}")
def patch_tag_rule(
    rule_id: int,
    body: TagRuleUpdate,
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    rule = update_tag_rule(org_id=auth.org_id, rule_id=rule_id, keywords=body.keywords)
    enqueue_org_tag_rules(org_id=auth.org_id)
    audit(
        auth.org_id,
        auth.user.id,
        "tag_rule.updated",
        {"type": "tag_rule", "id": rule["id"]},
    )
    return rule


@app.delete("/tag-rules/{rule_id}")
def remove_tag_rule(
    rule_id: int,
    auth: AuthContext = Depends(require("admin", "manager")),
) -> dict[str, object]:
    payload = delete_tag_rule(org_id=auth.org_id, rule_id=rule_id)
    audit(
        auth.org_id,
        auth.user.id,
        "tag_rule.deleted",
        {"type": "tag_rule", "id": rule_id},
    )
    return payload


@app.get("/mention-tags")
def get_mention_tags(
    auth: AuthContext = Depends(require()),
    mention_id: int | None = Query(default=None),
    include_removed: bool = Query(default=True),
) -> dict[str, object]:
    return list_mention_tags(
        org_id=auth.org_id,
        mention_id=mention_id,
        include_removed=include_removed,
    )


@app.post("/mention-tags")
def post_mention_tag(
    body: MentionTagCreate,
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    row = assign_mention_tag(
        org_id=auth.org_id,
        mention_id=body.mention_id,
        tag_id=body.tag_id,
        source=body.source,
    )
    audit(
        auth.org_id,
        auth.user.id,
        "mention_tag.assigned",
        {
            "type": "mention_tag",
            "id": row["id"],
            "mention_id": row["mention_id"],
            "tag_id": row["tag_id"],
            "source": row["source"],
        },
    )
    return row


@app.patch("/mention-tags/{mention_tag_id}")
def patch_mention_tag(
    mention_tag_id: int,
    body: MentionTagUpdate,
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    row = update_mention_tag(
        org_id=auth.org_id,
        mention_tag_id=mention_tag_id,
        removed=body.removed,
        source=body.source,
    )
    audit(
        auth.org_id,
        auth.user.id,
        "mention_tag.updated",
        {
            "type": "mention_tag",
            "id": row["id"],
            "mention_id": row["mention_id"],
            "tag_id": row["tag_id"],
            "removed": row["removed"],
            "source": row["source"],
        },
    )
    return row


@app.delete("/mention-tags/{mention_tag_id}")
def remove_mention_tag(
    mention_tag_id: int,
    auth: AuthContext = Depends(require("admin", "manager")),
) -> dict[str, object]:
    payload = delete_mention_tag(org_id=auth.org_id, mention_tag_id=mention_tag_id)
    audit(
        auth.org_id,
        auth.user.id,
        "mention_tag.deleted",
        {"type": "mention_tag", "id": mention_tag_id},
    )
    return payload


@app.get("/themes")
def get_themes(auth: AuthContext = Depends(require())) -> dict[str, object]:
    return list_themes(org_id=auth.org_id)


@app.post("/themes/extract")
def post_theme_extract(
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    msg_id = enqueue_org_theme_extract(org_id=auth.org_id)
    audit(
        auth.org_id,
        auth.user.id,
        "theme.extract_queued",
        {"type": "themes", "msg_id": msg_id},
    )
    return {"org_id": auth.org_id, "queued": True, "msg_id": msg_id}


@app.get("/themes/samples")
def get_theme_samples(
    auth: AuthContext = Depends(require("admin", "manager")),
) -> dict[str, object]:
    return {"org_id": auth.org_id, "samples": extract_fake_theme_samples()}


@app.get("/cohorts/options")
def get_cohort_options(auth: AuthContext = Depends(require())) -> dict[str, object]:
    return list_cohort_options(org_id=auth.org_id)


@app.post("/cohorts/compare")
def post_cohort_compare(
    body: CohortCompareRequest,
    auth: AuthContext = Depends(require()),
) -> dict[str, object]:
    return compare_cohorts(
        org_id=auth.org_id,
        cohorts=[item.model_dump(by_alias=True) for item in body.cohorts],
    )


@app.post("/cohorts/compare.csv")
def post_cohort_compare_csv(
    body: CohortCompareRequest,
    auth: AuthContext = Depends(require()),
) -> PlainTextResponse:
    csv_text = compare_cohorts_csv(
        org_id=auth.org_id,
        cohorts=[item.model_dump(by_alias=True) for item in body.cohorts],
    )
    return PlainTextResponse(
        csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=cohort-compare.csv"},
    )


@app.patch("/themes/{theme_id}")
def patch_theme(
    theme_id: int,
    body: ThemeUpdate,
    auth: AuthContext = Depends(require("admin", "manager", "agent")),
) -> dict[str, object]:
    theme = update_theme(
        org_id=auth.org_id,
        theme_id=theme_id,
        name=body.name,
        status=body.status,
    )
    action = "theme.approved" if body.status == "approved" else "theme.updated"
    if body.name and body.status != "approved":
        action = "theme.renamed"
    audit(
        auth.org_id,
        auth.user.id,
        action,
        {
            "type": "theme",
            "id": theme["id"],
            "name": theme["name"],
            "status": theme["status"],
        },
    )
    return theme

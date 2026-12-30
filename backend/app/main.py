from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.org_scope import OrgScopeError, filter_by_org_id

app = FastAPI(title="Sentiment Analysis API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory sample rows used only to demonstrate org-scoped business queries.
_BUSINESS_ROWS = [
    {"id": "1", "org_id": "org_a", "label": "alpha"},
    {"id": "2", "org_id": "org_b", "label": "beta"},
]


@app.get("/health")
def health() -> dict[str, object]:
    settings = get_settings()
    return {
        "status": "ok",
        "config": settings.public_status(),
    }


@app.get("/api/records")
def list_records(org_id: str | None = Query(default=None)) -> dict[str, object]:
    try:
        records = filter_by_org_id(_BUSINESS_ROWS, org_id)
    except OrgScopeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"org_id": org_id, "records": records}

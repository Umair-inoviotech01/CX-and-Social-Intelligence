from app.config import get_settings
from app.gbp.base import GbpClient
from app.gbp.live import LiveGbpClient
from app.gbp.mock import MockGbpClient
from app.org_scope import require_org_id


def get_gbp_client(org_id: str | None = None) -> GbpClient:
    mode = (get_settings().gbp_mode or "mock").strip().lower()
    if mode == "live":
        scoped_org_id = require_org_id(org_id)
        return LiveGbpClient(org_id=scoped_org_id)
    return MockGbpClient(persist=True)

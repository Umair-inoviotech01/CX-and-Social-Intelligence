from fastapi.testclient import TestClient

from app.auth import AuthUser
from app.main import app
from app.media import SIZE_LIMITS, read_upload
from app.media_analysis import UnconfiguredMediaAnalyzer, analyze_media_asset

client = TestClient(app)
AUTH_HEADERS = {"Authorization": "Bearer valid", "X-Org-Id": "1"}


def _auth(monkeypatch, role: str = "admin") -> None:
    monkeypatch.setattr(
        "app.auth.verify_access_token",
        lambda token: AuthUser(id="user-1", email="user@example.com"),
    )
    monkeypatch.setattr(
        "app.auth.get_membership",
        lambda user_id, org_id: {"user_id": user_id, "org_id": org_id, "role": role},
    )
    monkeypatch.setattr("app.main.audit", lambda *args, **kwargs: None)


def test_media_list_requires_auth() -> None:
    response = client.get("/media")
    assert response.status_code == 401


def test_viewer_cannot_upload_media(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    response = client.post(
        "/media",
        headers=AUTH_HEADERS,
        data={"type": "image"},
        files={"file": ("photo.jpg", b"fake-image", "image/jpeg")},
    )
    assert response.status_code == 403


def test_upload_rejects_unsupported_type(monkeypatch) -> None:
    _auth(monkeypatch)
    response = client.post(
        "/media",
        headers=AUTH_HEADERS,
        data={"type": "image"},
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert response.status_code == 400
    assert "content type" in response.json()["detail"].lower()


def test_upload_rejects_oversize_image(monkeypatch) -> None:
    _auth(monkeypatch)
    payload = b"x" * (SIZE_LIMITS["image"] + 1)
    response = client.post(
        "/media",
        headers=AUTH_HEADERS,
        data={"type": "image"},
        files={"file": ("photo.jpg", payload, "image/jpeg")},
    )
    assert response.status_code == 400
    assert "10 MB" in response.json()["detail"]


def test_upload_creates_asset_and_queues_one_job(monkeypatch) -> None:
    _auth(monkeypatch, role="agent")
    captured = {}

    async def fake_read_upload(file, media_type):
        captured["media_type"] = media_type
        captured["filename"] = file.filename
        return b"image-bytes", "image/jpeg", ".jpg"

    def fake_create_media_asset(**kwargs):
        captured.update(kwargs)
        return {
            "id": 21,
            "org_id": kwargs["org_id"],
            "type": kwargs["media_type"],
            "status": "queued",
            "signed_url": "https://example.supabase.co/storage/v1/object/sign/media-assets/1/a.jpg?token=abc",
            "signed_url_expires_in": 60,
            "msg_id": 9,
        }

    monkeypatch.setattr("app.main.read_upload", fake_read_upload)
    monkeypatch.setattr("app.main.create_media_asset", fake_create_media_asset)
    response = client.post(
        "/media",
        headers=AUTH_HEADERS,
        data={"type": "image", "mention_id": "4"},
        files={"file": ("photo.jpg", b"image-bytes", "image/jpeg")},
    )
    body = response.json()
    assert response.status_code == 200
    assert captured["org_id"] == "1"
    assert captured["media_type"] == "image"
    assert captured["mention_id"] == 4
    assert body["status"] == "queued"
    assert body["signed_url_expires_in"] == 60
    assert "token=abc" in body["signed_url"]
    assert "sb_secret" not in response.text.lower()


def test_list_and_detail_are_org_scoped(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    listed = {}
    detailed = {}

    def fake_list_media_assets(*, org_id):
        listed["org_id"] = org_id
        return {
            "org_id": org_id,
            "assets": [
                {
                    "id": 21,
                    "type": "image",
                    "status": "queued",
                    "signed_url": "https://signed.example/asset",
                    "signed_url_expires_in": 60,
                }
            ],
        }

    def fake_get_media_asset(*, org_id, asset_id):
        detailed["org_id"] = org_id
        detailed["asset_id"] = asset_id
        return {
            "id": asset_id,
            "org_id": org_id,
            "type": "image",
            "status": "ready",
            "signed_url": "https://signed.example/asset",
            "signed_url_expires_in": 60,
            "findings": [],
        }

    monkeypatch.setattr("app.main.list_media_assets", fake_list_media_assets)
    monkeypatch.setattr("app.main.get_media_asset", fake_get_media_asset)

    listed_response = client.get("/media", headers=AUTH_HEADERS)
    detail_response = client.get("/media/21", headers=AUTH_HEADERS)
    assert listed_response.status_code == 200
    assert detail_response.status_code == 200
    assert listed == {"org_id": "1"}
    assert detailed == {"org_id": "1", "asset_id": 21}
    assert listed_response.json()["assets"][0]["signed_url"].startswith("https://")
    assert detail_response.json()["findings"] == []


def test_media_analysis_job_requires_org_and_asset(monkeypatch) -> None:
    from worker import process_job

    called = {}

    def fake_analyze_media_asset(*, org_id, asset_id):
        called["org_id"] = org_id
        called["asset_id"] = asset_id
        return {"id": asset_id, "status": "failed"}

    monkeypatch.setattr("app.media_analysis.analyze_media_asset", fake_analyze_media_asset)
    monkeypatch.setattr("app.alerts.evaluate_org_alerts", lambda org_id: {"created": 0})
    monkeypatch.setattr(
        "app.tags.apply_org_tag_rules",
        lambda org_id: {"assigned": 0},
    )
    monkeypatch.setattr(
        "app.theme_store.extract_org_themes",
        lambda org_id: {"created": 0, "assigned": 0, "merged": 0},
    )

    class FakeCursor:
        def execute(self, sql, params=None):
            self.sql = sql
            self.params = params

        def fetchone(self):
            return {"msg_id": 11}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    class FakeConn:
        def __init__(self):
            self.archived = []

        def cursor(self):
            return FakeCursor()

        def commit(self):
            return None

        def rollback(self):
            return None

    conn = FakeConn()

    def fake_archive(connection, msg_id):
        connection.archived.append(msg_id)

    monkeypatch.setattr("worker.archive_job", fake_archive)
    result = process_job(
        conn,
        {
            "msg_id": 11,
            "read_ct": 1,
            "message": {"type": "media_analysis", "org_id": 1, "asset_id": 21},
        },
    )
    assert result == "succeeded"
    assert called == {"org_id": "1", "asset_id": 21}
    assert conn.archived == [11]


def test_unconfigured_analyzer_marks_asset_failed(monkeypatch) -> None:
    updates = []

    class FakeCursor:
        def __init__(self):
            self.rowcount = 1
            self._row = {
                "id": 21,
                "org_id": 1,
                "mention_id": None,
                "type": "image",
                "storage_path": "1/abc.jpg",
                "status": "queued",
            }

        def execute(self, sql, params=None):
            updates.append((" ".join(sql.split()).lower(), params))

        def fetchone(self):
            return self._row

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    class FakeConn:
        def cursor(self):
            return FakeCursor()

        def commit(self):
            return None

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    monkeypatch.setattr("app.media_analysis.get_connection", lambda: FakeConn())
    monkeypatch.setattr(
        "app.media_analysis.get_media_analyzer",
        lambda: UnconfiguredMediaAnalyzer(),
    )
    result = analyze_media_asset(org_id="1", asset_id=21)
    assert result["status"] == "failed"
    assert "not configured" in result["error"]
    assert any("org_id" in sql for sql, _ in updates)
    assert any(params and "1" in [str(value) for value in params] for _, params in updates)


def test_read_upload_accepts_png_by_content_type() -> None:
    class FakeUpload:
        filename = "logo.png"
        content_type = "image/png"

        async def read(self):
            return b"png-bytes"

    import asyncio

    data, content_type, extension = asyncio.run(read_upload(FakeUpload(), "image"))
    assert data == b"png-bytes"
    assert content_type == "image/png"
    assert extension == ".png"

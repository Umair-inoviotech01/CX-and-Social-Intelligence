from app.media_ingest import ALLOWED_DOWNLOAD_SOURCES, ingest_source_media


def test_youtube_media_is_not_downloaded(monkeypatch) -> None:
    called = {"count": 0}

    def boom(**kwargs):
        called["count"] += 1
        raise AssertionError("youtube downloads must stay off")

    monkeypatch.setattr("app.media_ingest._mention_id", boom)
    saved = ingest_source_media(
        org_id="1",
        source_id=1,
        source_type="youtube",
        items=[{"external_id": "yt-1", "media_links": ["https://i.ytimg.com/vi/x/hq.jpg"]}],
    )
    assert saved == 0
    assert called["count"] == 0
    assert "youtube" not in ALLOWED_DOWNLOAD_SOURCES


def test_allowed_source_downloads_and_links_mention(monkeypatch) -> None:
    created = {}

    monkeypatch.setattr("app.media_ingest._mention_id", lambda **kwargs: 44)
    monkeypatch.setattr("app.media_ingest._already_saved", lambda **kwargs: False)
    monkeypatch.setattr(
        "app.media_ingest._download",
        lambda url, allowed_hosts: (b"abc", "image/jpeg", "image", ".jpg"),
    )
    monkeypatch.setattr(
        "app.media_ingest.assert_public_http_url",
        lambda url, allowed_hosts=None: url,
    )

    def fake_create(**kwargs):
        created.update(kwargs)
        return {"id": 7}

    monkeypatch.setattr("app.media_ingest.create_media_asset", fake_create)

    class FakeCursor:
        def execute(self, sql, params):
            created["update"] = params

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    class FakeConn:
        def cursor(self):
            return FakeCursor()

        def commit(self):
            created["committed"] = True

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    monkeypatch.setattr("app.media_ingest.get_connection", lambda: FakeConn())
    saved = ingest_source_media(
        org_id="1",
        source_id=3,
        source_type="rss",
        items=[{"external_id": "rss-1", "media_links": ["https://news.example.com/a.jpg"]}],
    )
    assert saved == 1
    assert created["mention_id"] == 44
    assert created["media_type"] == "image"

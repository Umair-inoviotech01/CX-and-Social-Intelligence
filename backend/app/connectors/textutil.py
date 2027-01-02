"""HTML cleanup and media-link extraction for collected mention text."""

from __future__ import annotations

from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin

MEDIA_SUFFIXES = (
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
    ".mp4",
    ".webm",
    ".mov",
    ".mp3",
    ".wav",
    ".ogg",
    ".m4a",
)


class _HtmlCollector(HTMLParser):
    def __init__(self, base_url: str | None) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.parts: list[str] = []
        self.media: list[str] = []

    def handle_data(self, data: str) -> None:
        text = data.strip()
        if text:
            self.parts.append(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key: value for key, value in attrs if value}
        candidates: list[str] = []
        if tag == "img" and values.get("src"):
            candidates.append(values["src"])
        if tag in {"video", "audio", "source"} and values.get("src"):
            candidates.append(values["src"])
        if tag == "a" and values.get("href"):
            href = values["href"]
            path = href.split("?", 1)[0].lower()
            if path.endswith(MEDIA_SUFFIXES):
                candidates.append(href)
        for raw in candidates:
            absolute = urljoin(self.base_url or "", raw)
            if absolute not in self.media:
                self.media.append(absolute)


def html_to_text(value: str | None, *, base_url: str | None = None) -> tuple[str, list[str]]:
    raw = unescape(value or "")
    if "<" not in raw:
        return raw.strip(), []
    parser = _HtmlCollector(base_url)
    parser.feed(raw)
    parser.close()
    return " ".join(parser.parts).strip(), parser.media

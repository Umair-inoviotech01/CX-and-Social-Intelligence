"""CSV sources are filled by file import, not by a live fetch."""

from app.connectors.base import MentionItem


class CsvConnector:
    source_name = "csv"

    def fetch(
        self,
        query: str,
        cursor: str | None,
    ) -> tuple[list[MentionItem], str | None]:
        raise RuntimeError("CSV sources are imported from a file. Use Mentions import.")

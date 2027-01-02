from app.tags import apply_org_tag_rules, mention_matches_keywords, whole_word_match


def test_whole_word_rules_do_not_match_inside_other_words() -> None:
    assert whole_word_match("We use UBL every day", "ubl")
    assert whole_word_match("Visit United Bank today", "united bank")
    assert not whole_word_match("The public page loaded", "ubl")
    assert mention_matches_keywords("Loved the sample brand latte", "sample brand, our brand")
    assert not mention_matches_keywords("brand new menu", "sample brand")


class FakeCursor:
    def __init__(self, conn: "FakeConn") -> None:
        self.conn = conn
        self._rows: list[dict] = []
        self.rowcount = 0

    def execute(self, sql, params=None):
        normalized = " ".join(sql.split()).lower()
        self.conn.statements.append((sql, tuple(params or ())))
        if "from public.tag_rules" in normalized:
            self._rows = list(self.conn.rules)
        elif "from public.mentions" in normalized:
            self._rows = list(self.conn.mentions)
        elif "from public.mention_tags" in normalized and "insert" not in normalized:
            self._rows = list(self.conn.mention_tags)
        elif "insert into public.mention_tags" in normalized:
            org_id, mention_id, tag_id = params
            key = (int(mention_id), int(tag_id))
            if key in self.conn.existing_keys:
                self._rows = []
                self.rowcount = 0
                return
            row = {
                "id": len(self.conn.mention_tags) + 1,
                "org_id": org_id,
                "mention_id": mention_id,
                "tag_id": tag_id,
                "source": "rule",
                "removed": False,
            }
            self.conn.mention_tags.append(row)
            self.conn.existing_keys.add(key)
            self._rows = [row]
            self.rowcount = 1
        else:
            self._rows = []

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None


class FakeConn:
    def __init__(self) -> None:
        self.statements: list[tuple] = []
        self.rules = [{"tag_id": 4, "keywords": "ubl, united bank"}]
        self.mentions = [
            {"id": 10, "body": "UBL opened a new branch", "extra_text": ""},
            {"id": 11, "body": "The public website is slow", "extra_text": ""},
            {"id": 12, "body": "Photo attached", "extra_text": "United Bank receipt"},
            {"id": 13, "body": "UBL card declined", "extra_text": ""},
        ]
        self.mention_tags = [
            {
                "id": 1,
                "mention_id": 13,
                "tag_id": 4,
                "removed": True,
            }
        ]
        self.existing_keys = {(13, 4)}

    def cursor(self):
        return FakeCursor(self)

    def commit(self):
        return None

    def rollback(self):
        return None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None


def test_apply_org_tag_rules_is_org_scoped_and_skips_removed(monkeypatch) -> None:
    conn = FakeConn()
    monkeypatch.setattr("app.tags.get_connection", lambda: conn)
    result = apply_org_tag_rules(org_id="1")
    assert result["org_id"] == "1"
    assert result["assigned"] == 2
    assert result["skipped_removed"] == 1
    assigned_ids = {
        (int(row["mention_id"]), int(row["tag_id"]))
        for row in conn.mention_tags
        if not row.get("removed")
    }
    assert (10, 4) in assigned_ids
    assert (12, 4) in assigned_ids
    assert (11, 4) not in assigned_ids
    assert all("org_id" in sql.lower() for sql, _params in conn.statements)
    assert all(params and str(params[0]) == "1" for _sql, params in conn.statements)

    second = apply_org_tag_rules(org_id="1")
    assert second["assigned"] == 0
    assert second["skipped_existing"] == 2
    assert second["skipped_removed"] == 1

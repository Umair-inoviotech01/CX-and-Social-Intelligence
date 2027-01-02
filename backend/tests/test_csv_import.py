from app.csv_import import import_mentions_csv


def test_csv_import_inserts_org_scoped_mentions(monkeypatch) -> None:
    executed = []

    class FakeCursor:
        def __init__(self):
            self.rowcount = 1
            self._row = {"id": 9}

        def execute(self, sql, params):
            executed.append((sql, params))
            if "insert into public.sources" in sql.lower():
                self._row = {"id": 9}
            else:
                self.rowcount = 1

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

    monkeypatch.setattr("app.csv_import.get_connection", lambda: FakeConn())
    result = import_mentions_csv(
        org_id="1",
        filename="reddit.csv",
        raw=b"external_id,text,author,type\nrd-1,Loved the shop,mina,feedback\n",
    )
    assert result["org_id"] == "1"
    assert result["inserted"] == 1
    mention_insert = next(sql for sql, _params in executed if "insert into public.mentions" in sql.lower())
    assert "org_id" in mention_insert
    assert executed[1][1][0] == "1"

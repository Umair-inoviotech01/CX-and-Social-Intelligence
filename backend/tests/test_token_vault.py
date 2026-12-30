from cryptography.fernet import Fernet

from app.token_vault import decrypt_token, delete_token, encrypt_token, read_token, save_token


def test_encrypted_token_is_unreadable_without_key(monkeypatch) -> None:
    key = Fernet.generate_key().decode("utf-8")
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", key)
    ciphertext = encrypt_token("plain-oauth-token")
    assert ciphertext != "plain-oauth-token"
    assert "plain-oauth-token" not in ciphertext
    assert decrypt_token(ciphertext) == "plain-oauth-token"


def test_save_read_delete_token_are_org_scoped(monkeypatch) -> None:
    key = Fernet.generate_key().decode("utf-8")
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", key)
    rows: dict[tuple[str, str], str] = {}

    class FakeCursor:
        def __init__(self) -> None:
            self._row = None
            self.rowcount = 0

        def execute(self, sql, params):
            normalized = " ".join(sql.split()).lower()
            if "insert into public.oauth_connections" in normalized:
                org_id, provider, encrypted = params
                rows[(str(org_id), provider)] = encrypted
            elif "select encrypted_token" in normalized:
                org_id, provider = params
                encrypted = rows.get((str(org_id), provider))
                self._row = {"encrypted_token": encrypted} if encrypted else None
            elif "delete from public.oauth_connections" in normalized:
                org_id, provider = params
                rows.pop((str(org_id), provider), None)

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

    monkeypatch.setattr("app.token_vault.get_connection", lambda: FakeConn())
    save_token(1, "test", "plain-oauth-token")
    stored = rows[("1", "test")]
    assert stored != "plain-oauth-token"
    assert "plain-oauth-token" not in stored
    assert read_token(1, "test") == "plain-oauth-token"
    assert read_token(2, "test") is None
    delete_token(1, "test")
    assert read_token(1, "test") is None


def test_frontend_has_no_token_vault_routes() -> None:
    from pathlib import Path

    frontend_src = Path(__file__).resolve().parents[2] / "frontend" / "src"
    source = "\n".join(
        path.read_text(encoding="utf-8")
        for path in frontend_src.rglob("*")
        if path.is_file() and path.suffix in {".js", ".jsx"}
    )
    assert "encrypted_token" not in source
    assert "read_token" not in source
    assert "refresh_token" not in source
    assert "client_secret" not in source
    assert "GOOGLE_OAUTH_CLIENT_SECRET" not in source

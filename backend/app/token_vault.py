from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings
from app.db import get_connection
from app.org_scope import require_org_id


class TokenVaultError(RuntimeError):
    """Raised when token encryption or vault access fails."""


def _fernet() -> Fernet:
    key = get_settings().token_encryption_key
    if not key:
        raise TokenVaultError("TOKEN_ENCRYPTION_KEY is required")
    try:
        return Fernet(key.encode("utf-8"))
    except (ValueError, TypeError) as exc:
        raise TokenVaultError("TOKEN_ENCRYPTION_KEY is invalid") from exc


def encrypt_token(token: str) -> str:
    if not token:
        raise TokenVaultError("token is required")
    return _fernet().encrypt(token.encode("utf-8")).decode("utf-8")


def decrypt_token(encrypted_token: str) -> str:
    try:
        return _fernet().decrypt(encrypted_token.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise TokenVaultError("stored token could not be decrypted") from exc


def save_token(org_id: str | int, provider: str, token: str) -> None:
    scoped_org_id = require_org_id(str(org_id) if org_id is not None else None)
    normalized_provider = (provider or "").strip().lower()
    if not normalized_provider:
        raise TokenVaultError("provider is required")

    encrypted = encrypt_token(token)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                insert into public.oauth_connections (org_id, provider, encrypted_token)
                values (%s, %s, %s)
                on conflict (org_id, provider)
                do update set
                    encrypted_token = excluded.encrypted_token,
                    updated_at = now()
                """,
                (scoped_org_id, normalized_provider, encrypted),
            )
        conn.commit()


def read_token(org_id: str | int, provider: str) -> str | None:
    """Return a decrypted token for backend use only. Never send this to the frontend."""
    scoped_org_id = require_org_id(str(org_id) if org_id is not None else None)
    normalized_provider = (provider or "").strip().lower()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select encrypted_token
                from public.oauth_connections
                where org_id = %s
                  and provider = %s
                """,
                (scoped_org_id, normalized_provider),
            )
            row = cur.fetchone()
    if row is None:
        return None
    return decrypt_token(row["encrypted_token"])


def delete_token(org_id: str | int, provider: str) -> None:
    scoped_org_id = require_org_id(str(org_id) if org_id is not None else None)
    normalized_provider = (provider or "").strip().lower()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                delete from public.oauth_connections
                where org_id = %s
                  and provider = %s
                """,
                (scoped_org_id, normalized_provider),
            )
        conn.commit()

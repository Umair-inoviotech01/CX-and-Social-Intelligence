from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app

client = TestClient(app)

BACKEND_SECRET_KEYS = (
    "SUPABASE_SECRET_KEY",
    "DATABASE_URL",
    "TOKEN_ENCRYPTION_KEY",
    "WEBHOOK_SECRET",
    "YOUTUBE_API_KEY",
    "GOOGLE_OAUTH_CLIENT_SECRET",
    "GEMINI_API_KEY",
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_health_does_not_leak_secret_values(monkeypatch) -> None:
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "sb_secret_test_value")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost/db")
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", "encryption-secret")
    monkeypatch.setenv("WEBHOOK_SECRET", "webhook-secret")
    monkeypatch.setenv("YOUTUBE_API_KEY", "youtube-secret")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "google-oauth-secret")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-secret")

    response = client.get("/health")
    body = response.text

    assert response.status_code == 200
    assert "sb_secret_test_value" not in body
    assert "postgresql://user:pass@localhost/db" not in body
    assert "encryption-secret" not in body
    assert "webhook-secret" not in body
    assert "youtube-secret" not in body
    assert "google-oauth-secret" not in body
    assert "gemini-secret" not in body


def test_settings_public_status_hides_values() -> None:
    settings = Settings(
        supabase_url="https://example.supabase.co",
        supabase_secret_key="sb_secret_hidden",
        database_url="postgresql://hidden",
        token_encryption_key="hidden-key",
        webhook_secret="hidden-webhook",
        youtube_api_key="hidden-youtube",
        google_oauth_client_secret="hidden-google-secret",
        gemini_api_key="hidden-gemini",
    )
    status = settings.public_status()
    dumped = str(status)

    assert status["supabase_secret_key_configured"] is True
    assert "sb_secret_hidden" not in dumped
    assert "postgresql://hidden" not in dumped
    assert "hidden-key" not in dumped
    assert "hidden-webhook" not in dumped
    assert "hidden-youtube" not in dumped
    assert "hidden-google-secret" not in dumped
    assert "hidden-gemini" not in dumped


def test_frontend_env_example_contains_only_public_keys() -> None:
    example = (REPO_ROOT / "frontend" / ".env.example").read_text(encoding="utf-8")
    assert "VITE_SUPABASE_URL=" in example
    assert "VITE_SUPABASE_PUBLISHABLE_KEY=" in example
    for secret_key in BACKEND_SECRET_KEYS:
        assert secret_key not in example
        assert f"VITE_{secret_key}" not in example


def test_frontend_source_does_not_reference_backend_secrets() -> None:
    frontend_src = REPO_ROOT / "frontend" / "src"
    source = "\n".join(
        path.read_text(encoding="utf-8")
        for path in frontend_src.rglob("*")
        if path.is_file() and path.suffix in {".js", ".jsx", ".ts", ".tsx"}
    )
    for secret_key in BACKEND_SECRET_KEYS:
        assert secret_key not in source
        assert f"VITE_{secret_key}" not in source

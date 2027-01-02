from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Backend-only configuration. Secret values never leave this process."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    supabase_url: str = ""
    supabase_secret_key: str = ""
    database_url: str = ""
    token_encryption_key: str = ""
    webhook_secret: str = ""
    youtube_api_key: str = ""
    gbp_mode: str = "mock"
    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""
    google_oauth_redirect_uri: str = ""
    google_oauth_success_url: str = "http://127.0.0.1:15173/"
    media_analyzer: str = "local"
    tesseract_cmd: str = ""
    yolo_model: str = "yolov8n.pt"
    ffmpeg_path: str = ""
    media_keyframe_fps: float = 1.0
    media_max_keyframes: int = 12
    whisper_model: str = "small"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    sentiment_provider: str = "mock"
    theme_provider: str = "mock"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_fake_data_only: bool = True
    stackexchange_key: str = ""
    stackexchange_site: str = "stackoverflow"
    scraper_allowed_domains: str = ""
    scraper_delay_seconds: float = 1.0
    scraper_timeout_ms: int = 15000
    scraper_max_pages: int = 3
    media_download_timeout_seconds: float = 20.0

    def allowed_scraper_domains(self) -> set[str]:
        return {
            part.strip().lower().rstrip(".")
            for part in self.scraper_allowed_domains.split(",")
            if part.strip()
        }

    def public_status(self) -> dict[str, bool]:
        """Report whether required settings are present without exposing values."""
        return {
            "supabase_url_configured": bool(self.supabase_url),
            "supabase_secret_key_configured": bool(self.supabase_secret_key),
            "database_url_configured": bool(self.database_url),
            "token_encryption_key_configured": bool(self.token_encryption_key),
            "webhook_secret_configured": bool(self.webhook_secret),
            "youtube_api_key_configured": bool(self.youtube_api_key),
            "google_oauth_client_id_configured": bool(self.google_oauth_client_id),
            "google_oauth_client_secret_configured": bool(self.google_oauth_client_secret),
            "gemini_api_key_configured": bool(self.gemini_api_key),
        }


def get_settings() -> Settings:
    return Settings()

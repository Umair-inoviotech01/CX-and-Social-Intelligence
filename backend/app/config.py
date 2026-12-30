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

    def public_status(self) -> dict[str, bool]:
        """Report whether required settings are present without exposing values."""
        return {
            "supabase_url_configured": bool(self.supabase_url),
            "supabase_secret_key_configured": bool(self.supabase_secret_key),
            "database_url_configured": bool(self.database_url),
            "token_encryption_key_configured": bool(self.token_encryption_key),
            "webhook_secret_configured": bool(self.webhook_secret),
            "youtube_api_key_configured": bool(self.youtube_api_key),
        }


def get_settings() -> Settings:
    return Settings()

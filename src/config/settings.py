"""Application settings loaded from environment variables and `.env`.

All runtime paths, API keys, and scheduler defaults flow through this module so
tests and alternative deployments can override configuration cleanly by passing
a custom `Settings` instance.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed environment settings for PersonalAgent."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM provider credentials
    openrouter_api_key: str = ""
    google_api_key: str = ""
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    ollama_base_url: str = "http://localhost:11434"

    # Persistence and configuration file paths
    sqlite_db_path: str = "data/checkpoints.db"
    mock_state_path: str = "data/mock_state.json"
    models_config_path: str = "config/models.yaml"
    profile_config_path: str = "config/profile.yaml"

    # Background scheduler settings
    scheduler_enabled: bool = False
    timezone: str = "America/Sao_Paulo"


def get_settings() -> Settings:
    """Load and return current application settings."""
    return Settings()

"""Application settings and profile YAML helpers.

All runtime paths, API keys, and scheduler defaults flow through this module so
tests and alternative deployments can override configuration cleanly by passing
a custom `Settings` instance.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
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
    models_config_path: str = "config/models.yaml"
    profile_config_path: str = "config/profile.yaml"

    # Background scheduler settings
    scheduler_enabled: bool = False
    timezone: str = "America/Sao_Paulo"

    # Optional Telegram entry point settings
    telegram_enabled: bool = False
    telegram_bot_token: str = ""
    telegram_allowed_user_ids: str = ""

    # Optional webhook token for POST /api/webhooks/{task}
    webhook_secret: str = ""

    # Optional IMAP email reader settings (for real inbox checks)
    imap_host: str = ""
    imap_port: int = 993
    imap_username: str = ""
    imap_password: str = ""
    imap_mailbox: str = "INBOX"
    imap_lookback_days: int = 2


def get_settings() -> Settings:
    """Load and return current application settings."""
    return Settings()


def parse_allowed_user_ids(raw: str) -> tuple[int, ...]:
    """Parse a comma-separated list of integer Telegram user IDs."""
    if not raw or not raw.strip():
        return ()
    result: list[int] = []
    seen: set[int] = set()
    for part in raw.split(","):
        token = part.strip()
        if not token:
            continue
        try:
            user_id = int(token)
        except ValueError as exc:
            raise ValueError(
                f"Invalid Telegram user ID {token!r}. Expected comma-separated integers."
            ) from exc
        if user_id not in seen:
            seen.add(user_id)
            result.append(user_id)
    return tuple(result)


def load_profile(path: str | Path | None = None) -> dict[str, Any]:
    """Load the user profile YAML defensively, returning sensible defaults."""
    default_profile: dict[str, Any] = {
        "name": "Developer",
        "summary": "Software engineer seeking relevant engineering roles.",
        "target_roles": [],
        "skills": [],
        "preferred_locations": [],
    }
    if not path:
        return default_profile

    profile_path = Path(path)
    if not profile_path.exists():
        return default_profile

    raw = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return default_profile

    merged = dict(default_profile)
    merged.update(raw)
    return merged

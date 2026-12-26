"""Persistent runtime configuration overrides saved from the Settings UI.

Values saved to `data/runtime_config.json` (inside the persistent Docker volume
`agent_data`) override `.env` and `config/models.yaml` defaults without modifying
git-tracked files or committing secrets. Raw secret values are NEVER returned by
`public_view()`.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from personal_agent.config.settings import Settings

SECRET_KEYS = (
    "telegram_bot_token",
    "openrouter_api_key",
    "openai_api_key",
    "google_api_key",
    "anthropic_api_key",
    "webhook_secret",
)


@dataclass(frozen=True)
class EffectiveRuntimeConfig:
    """Merged runtime configuration (`.env` defaults + UI overrides)."""

    telegram_enabled: bool
    telegram_bot_token: str
    telegram_allowed_user_ids: str
    allowed_user_ids: tuple[int, ...]
    scheduler_enabled: bool
    timezone: str
    openrouter_api_key: str
    openai_api_key: str = ""
    google_api_key: str = ""
    anthropic_api_key: str = ""
    ollama_base_url: str = "http://localhost:11434"
    webhook_secret: str = ""
    model_overrides: dict[str, dict[str, Any]] = field(default_factory=dict)
    prompt_overrides: dict[str, str] = field(default_factory=dict)
    trigger_overrides: dict[str, dict[str, Any]] = field(default_factory=dict)


class RuntimeConfigStore:
    """Atomic JSON store for UI-managed runtime configuration overrides."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def load(self) -> dict[str, Any]:
        """Load persisted UI overrides, returning `{}` if no file exists yet."""
        if not self.path.exists():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return raw if isinstance(raw, dict) else {}

    def save(self, data: dict[str, Any]) -> None:
        """Persist overrides atomically as UTF-8 JSON."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(data, indent=2, ensure_ascii=False)
        fd, tmp_name = tempfile.mkstemp(
            dir=self.path.parent,
            prefix=f".{self.path.name}.",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
                tmp_file.write(payload)
            os.replace(tmp_name, self.path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    def resolve(self, settings: Settings) -> EffectiveRuntimeConfig:
        """Merge `.env` settings with persisted UI overrides."""
        overrides = self.load()

        telegram_enabled = bool(
            overrides["telegram_enabled"]
            if "telegram_enabled" in overrides
            else settings.telegram_enabled
        )
        telegram_bot_token = str(
            overrides["telegram_bot_token"]
            if "telegram_bot_token" in overrides
            else settings.telegram_bot_token
        ).strip()
        telegram_allowed_raw = str(
            overrides["telegram_allowed_user_ids"]
            if "telegram_allowed_user_ids" in overrides
            else settings.telegram_allowed_user_ids
        ).strip()
        scheduler_enabled = bool(
            overrides["scheduler_enabled"]
            if "scheduler_enabled" in overrides
            else settings.scheduler_enabled
        )
        timezone = (
            str(overrides["timezone"] if "timezone" in overrides else settings.timezone).strip()
            or settings.timezone
        )
        openrouter_api_key = str(
            overrides["openrouter_api_key"]
            if "openrouter_api_key" in overrides
            else settings.openrouter_api_key
        ).strip()
        openai_api_key = str(
            overrides["openai_api_key"]
            if "openai_api_key" in overrides
            else settings.openai_api_key
        ).strip()
        google_api_key = str(
            overrides["google_api_key"]
            if "google_api_key" in overrides
            else settings.google_api_key
        ).strip()
        anthropic_api_key = str(
            overrides["anthropic_api_key"]
            if "anthropic_api_key" in overrides
            else settings.anthropic_api_key
        ).strip()
        ollama_base_url = (
            str(
                overrides["ollama_base_url"]
                if "ollama_base_url" in overrides
                else settings.ollama_base_url
            ).strip()
            or settings.ollama_base_url
        )
        webhook_secret = str(overrides.get("webhook_secret") or "").strip()
        raw_model_overrides = overrides.get("model_overrides")
        model_overrides = (
            {
                str(role): dict(cfg)
                for role, cfg in raw_model_overrides.items()
                if isinstance(cfg, dict)
            }
            if isinstance(raw_model_overrides, dict)
            else {}
        )
        raw_prompt_overrides = overrides.get("prompt_overrides")
        prompt_overrides = (
            {
                str(key): str(val)
                for key, val in raw_prompt_overrides.items()
                if isinstance(val, str) and val.strip()
            }
            if isinstance(raw_prompt_overrides, dict)
            else {}
        )
        raw_trigger_overrides = overrides.get("trigger_overrides")
        trigger_overrides = (
            {
                str(tid): dict(cfg)
                for tid, cfg in raw_trigger_overrides.items()
                if isinstance(cfg, dict)
            }
            if isinstance(raw_trigger_overrides, dict)
            else {}
        )

        return EffectiveRuntimeConfig(
            telegram_enabled=telegram_enabled,
            telegram_bot_token=telegram_bot_token,
            telegram_allowed_user_ids=telegram_allowed_raw,
            allowed_user_ids=parse_allowed_user_ids(telegram_allowed_raw),
            scheduler_enabled=scheduler_enabled,
            timezone=timezone,
            openrouter_api_key=openrouter_api_key,
            openai_api_key=openai_api_key,
            google_api_key=google_api_key,
            anthropic_api_key=anthropic_api_key,
            ollama_base_url=ollama_base_url,
            webhook_secret=webhook_secret,
            model_overrides=model_overrides,
            prompt_overrides=prompt_overrides,
            trigger_overrides=trigger_overrides,
        )

    def effective_settings(self, settings: Settings) -> Settings:
        """Return a `Settings` copy with UI provider/scheduler/telegram overrides applied."""
        eff = self.resolve(settings)
        return settings.model_copy(
            update={
                "openrouter_api_key": eff.openrouter_api_key,
                "openai_api_key": eff.openai_api_key,
                "google_api_key": eff.google_api_key,
                "anthropic_api_key": eff.anthropic_api_key,
                "ollama_base_url": eff.ollama_base_url,
                "telegram_enabled": eff.telegram_enabled,
                "telegram_bot_token": eff.telegram_bot_token,
                "telegram_allowed_user_ids": eff.telegram_allowed_user_ids,
                "scheduler_enabled": eff.scheduler_enabled,
                "timezone": eff.timezone,
            }
        )

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        """Apply a validated partial update to persisted overrides.

        Secret fields are write-only:
        - Omitted or blank string keeps the existing value.
        - Passing `clear_<secret>: True` explicitly removes the saved secret.
        """
        data = self.load()

        for bool_key in ("telegram_enabled", "scheduler_enabled"):
            if bool_key in patch and patch[bool_key] is not None:
                data[bool_key] = bool(patch[bool_key])

        if "telegram_allowed_user_ids" in patch and patch["telegram_allowed_user_ids"] is not None:
            raw_ids = str(patch["telegram_allowed_user_ids"]).strip()
            parsed = parse_allowed_user_ids(raw_ids)
            data["telegram_allowed_user_ids"] = ",".join(str(uid) for uid in parsed)

        if "timezone" in patch and patch["timezone"] is not None:
            tz = str(patch["timezone"]).strip()
            if tz:
                data["timezone"] = tz

        if "ollama_base_url" in patch and patch["ollama_base_url"] is not None:
            url = str(patch["ollama_base_url"]).strip()
            if url:
                data["ollama_base_url"] = url

        for secret_key in SECRET_KEYS:
            clear_key = f"clear_{secret_key}"
            if patch.get(clear_key):
                data[secret_key] = ""
                continue
            raw_secret = patch.get(secret_key)
            if isinstance(raw_secret, str) and raw_secret.strip():
                data[secret_key] = raw_secret.strip()

        if "model_overrides" in patch and isinstance(patch["model_overrides"], dict):
            data["model_overrides"] = patch["model_overrides"]

        if "prompt_overrides" in patch and isinstance(patch["prompt_overrides"], dict):
            data["prompt_overrides"] = patch["prompt_overrides"]

        if "trigger_overrides" in patch and isinstance(patch["trigger_overrides"], dict):
            data["trigger_overrides"] = patch["trigger_overrides"]

        self.save(data)
        return data

    def reset_model_overrides(self) -> dict[str, Any]:
        """Remove all UI model routing overrides so defaults fall back to `models.yaml`."""
        data = self.load()
        data.pop("model_overrides", None)
        self.save(data)
        return data

    def public_view(self, settings: Settings) -> dict[str, Any]:
        """Return non-secret settings + boolean configured flags ONLY."""
        effective = self.resolve(settings)
        return {
            "telegram_enabled": effective.telegram_enabled,
            "telegram_bot_token_configured": bool(effective.telegram_bot_token),
            "telegram_allowed_user_ids": effective.telegram_allowed_user_ids,
            "telegram_allowed_user_count": len(effective.allowed_user_ids),
            "scheduler_enabled": effective.scheduler_enabled,
            "timezone": effective.timezone,
            "openrouter_api_key_configured": bool(effective.openrouter_api_key),
            "openai_api_key_configured": bool(effective.openai_api_key),
            "google_api_key_configured": bool(effective.google_api_key),
            "anthropic_api_key_configured": bool(effective.anthropic_api_key),
            "ollama_base_url": effective.ollama_base_url,
            "webhook_secret_configured": bool(effective.webhook_secret),
        }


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

"""Persistent runtime configuration overrides saved from the Settings UI.

Values saved to `data/runtime_config.json` (inside the persistent Docker volume
`agent_data`) override `.env` defaults without modifying `.env` or committing
secrets to git. Raw secret values are NEVER returned by `public_view()`.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from personal_agent.config.settings import Settings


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

        return EffectiveRuntimeConfig(
            telegram_enabled=telegram_enabled,
            telegram_bot_token=telegram_bot_token,
            telegram_allowed_user_ids=telegram_allowed_raw,
            allowed_user_ids=parse_allowed_user_ids(telegram_allowed_raw),
            scheduler_enabled=scheduler_enabled,
            timezone=timezone,
            openrouter_api_key=openrouter_api_key,
        )

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        """Apply a validated partial update to persisted overrides.

        Secret fields (`telegram_bot_token`, `openrouter_api_key`) are write-only:
        - Omitted or blank string keeps the existing value.
        - Passing `clear_<secret>: True` explicitly removes the saved secret.
        """
        data = self.load()

        for bool_key in ("telegram_enabled", "scheduler_enabled"):
            if bool_key in patch and patch[bool_key] is not None:
                data[bool_key] = bool(patch[bool_key])

        if "telegram_allowed_user_ids" in patch and patch["telegram_allowed_user_ids"] is not None:
            raw_ids = str(patch["telegram_allowed_user_ids"]).strip()
            # Validate early so invalid IDs fail with a clear ValueError (HTTP 400).
            parsed = parse_allowed_user_ids(raw_ids)
            data["telegram_allowed_user_ids"] = ",".join(str(uid) for uid in parsed)

        if "timezone" in patch and patch["timezone"] is not None:
            tz = str(patch["timezone"]).strip()
            if tz:
                data["timezone"] = tz

        for secret_key in ("telegram_bot_token", "openrouter_api_key"):
            clear_key = f"clear_{secret_key}"
            if patch.get(clear_key):
                data[secret_key] = ""
                continue
            raw_secret = patch.get(secret_key)
            if isinstance(raw_secret, str) and raw_secret.strip():
                data[secret_key] = raw_secret.strip()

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

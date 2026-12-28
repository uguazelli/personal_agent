"""Role-based OpenRouter LLM factory driven by `config/models.yaml`.

Routing graph nodes through `get_llm(role)` keeps model choices in YAML rather
than hardcoded inside node functions.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import yaml
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from personal_agent.config.settings import Settings, get_settings

logger = logging.getLogger(__name__)

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


class RoleModelConfig(BaseModel):
    """Configuration for a single agent role in `config/models.yaml`."""

    provider: str = Field(..., min_length=1)
    model: str = Field(..., min_length=1)
    temperature: float = 0.0
    max_tokens: int | None = None


def load_model_configs(path: str | Path | None = None) -> dict[str, RoleModelConfig]:
    """Load per-role model configurations from the `roles:` mapping in YAML."""
    config_path = Path(path) if path is not None else Path(get_settings().models_config_path)
    if not config_path.exists():
        raise FileNotFoundError(f"Models config file not found: {config_path}")

    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Expected a YAML mapping in {config_path}, got {type(raw).__name__}")

    roles_section = raw.get("roles")
    if not isinstance(roles_section, dict) or not roles_section:
        raise ValueError(f"No `roles:` definitions found in {config_path}")

    return {
        role_name: RoleModelConfig.model_validate(role_cfg)
        for role_name, role_cfg in roles_section.items()
    }


def _get_role_config(role: str, *, path: str | Path | None = None) -> RoleModelConfig:
    configs = load_model_configs(path)
    if role not in configs:
        available = ", ".join(sorted(configs.keys()))
        raise ValueError(f"Unknown model role '{role}'. Available roles: {available}")
    return configs[role]


def get_model_label(role: str, *, path: str | Path | None = None) -> str:
    """Return a concise `provider:model` label for traces and logs."""
    cfg = _get_role_config(role, path=path)
    return f"{cfg.provider.strip().lower()}:{cfg.model}"


def safe_model_label(role: str, path: str | Path | None = None) -> str:
    """Return a display label for a role's configured model without crashing."""
    try:
        return get_model_label(role, path=path)
    except Exception:
        return role


def get_llm(role: str, *, settings: Settings | None = None) -> BaseChatModel:
    """Instantiate the configured OpenRouter chat model for `role`."""
    active_settings = settings if settings is not None else get_settings()
    cfg = _get_role_config(role, path=active_settings.models_config_path)
    provider = cfg.provider.strip().lower()
    if provider != "openrouter":
        raise ValueError(
            f"Unsupported provider '{cfg.provider}' for role '{role}'. "
            "Only 'openrouter' is supported."
        )
    if not active_settings.openrouter_api_key:
        raise ValueError(
            "OPENROUTER_API_KEY is required when using provider='openrouter'. "
            "Set it in `.env` or pass Settings(openrouter_api_key=...)."
        )

    logger.info("Routing role=%s to provider=openrouter model=%s", role, cfg.model)
    kwargs: dict[str, Any] = {"temperature": cfg.temperature}
    if cfg.max_tokens is not None:
        kwargs["max_tokens"] = cfg.max_tokens

    return ChatOpenAI(
        model=cfg.model,
        base_url=OPENROUTER_BASE_URL,
        api_key=active_settings.openrouter_api_key,
        **kwargs,
    )

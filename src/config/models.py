"""Multi-model LLM factory driven by `config/models.yaml`.

By routing every graph node through `get_llm(role)`, you can mix cheap, fast
models for routing/triage with stronger models for drafting — and switch
providers (OpenRouter, Gemini, Anthropic, OpenAI, Ollama) purely via YAML.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import yaml
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from src.config.settings import Settings, get_settings

logger = logging.getLogger(__name__)

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
SUPPORTED_PROVIDERS = ("openrouter", "gemini", "anthropic", "openai", "ollama")


class RoleModelConfig(BaseModel):
    """Configuration for a single agent role in `config/models.yaml`."""

    provider: str = Field(..., min_length=1)
    model: str = Field(..., min_length=1)
    temperature: float = 0.0
    max_tokens: int | None = None


def load_model_configs(path: str | Path | None = None) -> dict[str, RoleModelConfig]:
    """Load per-role model configurations from YAML.

    Accepts either a top-level `roles:` mapping or a flat role-to-config mapping.
    """
    config_path = Path(path) if path is not None else Path(get_settings().models_config_path)
    if not config_path.exists():
        raise FileNotFoundError(f"Models config file not found: {config_path}")

    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Expected a YAML mapping in {config_path}, got {type(raw).__name__}")

    roles_section = raw.get("roles", raw)
    if not isinstance(roles_section, dict) or not roles_section:
        raise ValueError(f"No role definitions found in {config_path}")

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


def get_llm(role: str, *, settings: Settings | None = None) -> BaseChatModel:
    """Instantiate the configured LangChain chat model for `role`.

    Defaults to OpenRouter via OpenAI-compatible `ChatOpenAI`, and supports
    optional direct providers via lazy imports so unused SDKs aren't required.
    """
    active_settings = settings if settings is not None else get_settings()
    cfg = _get_role_config(role, path=active_settings.models_config_path)
    provider = cfg.provider.strip().lower()

    logger.info("Routing role=%s to provider=%s model=%s", role, provider, cfg.model)

    common_kwargs: dict[str, Any] = {"temperature": cfg.temperature}
    if cfg.max_tokens is not None:
        common_kwargs["max_tokens"] = cfg.max_tokens

    if provider == "openrouter":
        if not active_settings.openrouter_api_key:
            raise ValueError(
                "OPENROUTER_API_KEY is required when using provider='openrouter'. "
                "Set it in `.env` or pass Settings(openrouter_api_key=...)."
            )
        return ChatOpenAI(
            model=cfg.model,
            base_url=OPENROUTER_BASE_URL,
            api_key=active_settings.openrouter_api_key,
            **common_kwargs,
        )

    if provider == "openai":
        if not active_settings.openai_api_key:
            raise ValueError(
                "OPENAI_API_KEY is required when using provider='openai'."
            )
        return ChatOpenAI(
            model=cfg.model,
            api_key=active_settings.openai_api_key,
            **common_kwargs,
        )

    if provider == "gemini":
        try:
            from langchain_google_genai import ChatGoogleGenerativeAI
        except ImportError as exc:
            raise ImportError(
                "Provider 'gemini' requires the optional 'gemini' extra. "
                "Install it with: uv sync --extra gemini"
            ) from exc
        if not active_settings.google_api_key:
            raise ValueError("GOOGLE_API_KEY is required when using provider='gemini'.")
        return ChatGoogleGenerativeAI(
            model=cfg.model,
            google_api_key=active_settings.google_api_key,
            **common_kwargs,
        )

    if provider == "anthropic":
        try:
            from langchain_anthropic import ChatAnthropic
        except ImportError as exc:
            raise ImportError(
                "Provider 'anthropic' requires the optional 'anthropic' extra. "
                "Install it with: uv sync --extra anthropic"
            ) from exc
        if not active_settings.anthropic_api_key:
            raise ValueError("ANTHROPIC_API_KEY is required when using provider='anthropic'.")
        return ChatAnthropic(
            model=cfg.model,
            api_key=active_settings.anthropic_api_key,
            **common_kwargs,
        )

    if provider == "ollama":
        try:
            from langchain_ollama import ChatOllama
        except ImportError as exc:
            raise ImportError(
                "Provider 'ollama' requires the optional 'ollama' extra. "
                "Install it with: uv sync --extra ollama"
            ) from exc
        ollama_kwargs: dict[str, Any] = {"temperature": cfg.temperature}
        if cfg.max_tokens is not None:
            ollama_kwargs["num_predict"] = cfg.max_tokens
        return ChatOllama(
            model=cfg.model,
            base_url=active_settings.ollama_base_url,
            **ollama_kwargs,
        )

    supported = ", ".join(SUPPORTED_PROVIDERS)
    raise ValueError(
        f"Unsupported provider '{cfg.provider}' for role '{role}'. Supported: {supported}"
    )

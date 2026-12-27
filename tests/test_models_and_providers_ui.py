"""Tests for per-role model routing overrides without modifying YAML."""

from __future__ import annotations

from personal_agent.config.models import get_llm, get_model_label, load_model_configs
from personal_agent.config.settings import Settings


def test_model_overrides_apply_without_modifying_yaml() -> None:
    base = load_model_configs()
    overrides = {
        "writer": {
            "provider": "openai",
            "model": "gpt-4o-mini",
            "temperature": 0.7,
            "max_tokens": 2048,
        }
    }
    merged = load_model_configs(overrides=overrides)
    assert merged["writer"].provider == "openai"
    assert merged["writer"].model == "gpt-4o-mini"
    assert merged["supervisor"] == base["supervisor"]
    assert get_model_label("writer", overrides=overrides) == "openai:gpt-4o-mini"

    settings = Settings(openai_api_key="test-openai-key")
    llm = get_llm("writer", settings=settings, overrides=overrides)
    model_name = getattr(llm, "model_name", None) or getattr(llm, "model", None)
    assert model_name == "gpt-4o-mini"

"""Tests for per-role model routing overrides without modifying YAML."""

from __future__ import annotations

from personal_agent.config.models import get_llm, get_model_label, load_model_configs
from personal_agent.config.settings import Settings


def test_model_overrides_apply_without_modifying_yaml() -> None:
    overrides = {
        "triage": {
            "provider": "openai",
            "model": "gpt-4o-mini",
            "temperature": 0.2,
            "max_tokens": 2048,
        }
    }
    merged = load_model_configs(overrides=overrides)
    assert merged["triage"].provider == "openai"
    assert merged["triage"].model == "gpt-4o-mini"
    assert get_model_label("triage", overrides=overrides) == "openai:gpt-4o-mini"

    settings = Settings(openai_api_key="test-openai-key")
    llm = get_llm("triage", settings=settings, overrides=overrides)
    model_name = getattr(llm, "model_name", None) or getattr(llm, "model", None)
    assert model_name == "gpt-4o-mini"

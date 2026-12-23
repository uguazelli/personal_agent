"""Tests for model configuration and multi-model LLM factory."""

from __future__ import annotations

from pathlib import Path

import pytest
from langchain_openai import ChatOpenAI

from personal_agent.config.models import (
    RoleModelConfig,
    get_llm,
    get_model_label,
    load_model_configs,
)
from personal_agent.config.settings import Settings

EXPECTED_ROLES = {"supervisor", "triage", "writer", "jira_planner", "chat"}


def test_load_model_configs_has_all_roles() -> None:
    configs = load_model_configs()
    assert EXPECTED_ROLES.issubset(configs.keys())
    for role in EXPECTED_ROLES:
        cfg = configs[role]
        assert isinstance(cfg, RoleModelConfig)
        assert cfg.provider == "openrouter"
        assert cfg.model


def test_get_model_label_returns_provider_and_model() -> None:
    for role in EXPECTED_ROLES:
        label = get_model_label(role)
        assert "openrouter" in label
        assert "/" in label


def test_get_llm_openrouter_constructs_chat_openai_without_network() -> None:
    settings = Settings(openrouter_api_key="test-openrouter-key")
    llm = get_llm("supervisor", settings=settings)
    assert isinstance(llm, ChatOpenAI)

    base_url = getattr(llm, "openai_api_base", None) or getattr(llm, "base_url", None)
    assert base_url is not None
    assert str(base_url).rstrip("/") == "https://openrouter.ai/api/v1"

    model_name = getattr(llm, "model_name", None) or getattr(llm, "model", None)
    assert model_name == load_model_configs()["supervisor"].model


def test_get_llm_unknown_role_raises() -> None:
    settings = Settings(openrouter_api_key="test-openrouter-key")
    with pytest.raises((KeyError, ValueError), match="nonexistent_role"):
        get_llm("nonexistent_role", settings=settings)


def test_get_model_label_unknown_role_raises() -> None:
    with pytest.raises((KeyError, ValueError), match="nonexistent_role"):
        get_model_label("nonexistent_role")


def test_get_llm_unknown_provider_raises(tmp_path: Path) -> None:
    bad_yaml = tmp_path / "models.yaml"
    bad_yaml.write_text(
        "roles:\n"
        "  supervisor:\n"
        "    provider: bogus_provider\n"
        "    model: bogus/model\n",
        encoding="utf-8",
    )
    settings = Settings(
        openrouter_api_key="test-key",
        models_config_path=str(bad_yaml),
    )
    with pytest.raises(ValueError, match="bogus_provider"):
        get_llm("supervisor", settings=settings)

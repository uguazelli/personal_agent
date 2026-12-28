"""Tests for model configuration, OpenRouter LLM factory, profile loading, and scheduler."""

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
from personal_agent.config.settings import Settings, load_profile
from personal_agent.scheduler import JOB_ID, AgentScheduler

EXPECTED_ROLES = {"triage"}


def test_load_model_configs_has_triage_role() -> None:
    configs = load_model_configs()
    assert set(configs.keys()) == EXPECTED_ROLES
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
    llm = get_llm("triage", settings=settings)
    assert isinstance(llm, ChatOpenAI)

    base_url = getattr(llm, "openai_api_base", None) or getattr(llm, "base_url", None)
    assert base_url is not None
    assert str(base_url).rstrip("/") == "https://openrouter.ai/api/v1"

    model_name = getattr(llm, "model_name", None) or getattr(llm, "model", None)
    assert model_name == load_model_configs()["triage"].model


def test_get_llm_unknown_role_raises() -> None:
    settings = Settings(openrouter_api_key="test-openrouter-key")
    with pytest.raises((KeyError, ValueError), match="nonexistent_role"):
        get_llm("nonexistent_role", settings=settings)


def test_get_model_label_unknown_role_raises() -> None:
    with pytest.raises((KeyError, ValueError), match="nonexistent_role"):
        get_model_label("nonexistent_role")


def test_get_llm_unsupported_provider_raises(tmp_path: Path) -> None:
    bad_yaml = tmp_path / "models.yaml"
    bad_yaml.write_text(
        "roles:\n"
        "  triage:\n"
        "    provider: bogus_provider\n"
        "    model: bogus/model\n",
        encoding="utf-8",
    )
    settings = Settings(
        openrouter_api_key="test-key",
        models_config_path=str(bad_yaml),
    )
    with pytest.raises(ValueError, match="bogus_provider"):
        get_llm("triage", settings=settings)


def test_load_profile_nested_schema_and_fallbacks(tmp_path: Path) -> None:
    missing = load_profile(tmp_path / "does_not_exist.yaml")
    assert missing["user"]["name"] == "Developer"
    assert missing["job_preferences"]["target_roles"] == []
    assert "name" not in missing

    empty_yaml = tmp_path / "empty.yaml"
    empty_yaml.write_text("", encoding="utf-8")
    empty = load_profile(empty_yaml)
    assert empty["job_preferences"]["skills"] == []

    real = load_profile("config/profile.yaml")
    assert "user" in real and "job_preferences" in real
    assert "name" not in real
    assert "target_roles" not in real
    assert "skills" not in real


@pytest.mark.asyncio
async def test_scheduler_starts_with_watch_job_and_invalid_tz_fallback() -> None:
    class DummyGraph:
        async def ainvoke(self, _state: dict) -> dict:
            return {}

    settings = Settings(scheduler_enabled=True, timezone="Invalid/Timezone")
    scheduler = AgentScheduler(graph=DummyGraph(), settings=settings)
    scheduler.start()
    try:
        status = scheduler.status()
        assert status["enabled"] is True
        assert status["running"] is True
        job_ids = {job["id"] for job in status["jobs"]}
        assert job_ids == {JOB_ID}
        assert all(job["next_run_time"] is not None for job in status["jobs"])
    finally:
        scheduler.stop()

    assert scheduler.status()["running"] is False

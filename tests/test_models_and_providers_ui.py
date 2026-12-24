"""Tests for Spec 005: LLM provider keys & per-role model routing overrides."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from personal_agent.api.app import create_app
from personal_agent.config.models import get_llm, get_model_label, load_model_configs
from personal_agent.config.runtime import RuntimeConfigStore
from personal_agent.config.settings import Settings
from personal_agent.integrations.mock import MockStore


class _DummyRunner:
    async def startup(self) -> None:
        pass

    async def shutdown(self) -> None:
        pass

    async def list_runs(self) -> list[dict[str, Any]]:
        return []

    async def get_run(self, _thread_id: str) -> dict[str, Any] | None:
        return None


class _DummyBot:
    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        pass

    async def restart(self) -> None:
        pass

    async def notify_run(self, _run: dict[str, Any]) -> None:
        pass

    def status(self) -> dict[str, Any]:
        return {
            "enabled": False,
            "running": False,
            "configured": False,
            "token_configured": False,
            "allowed_user_count": 0,
            "last_error": None,
        }


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        openrouter_api_key="sk-or-env-secret",
        openai_api_key="",
        google_api_key="",
        anthropic_api_key="",
        sqlite_db_path=str(tmp_path / "checkpoints.db"),
        mock_state_path=str(tmp_path / "mock_state.json"),
        runtime_config_path=str(tmp_path / "runtime_config.json"),
    )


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


def test_provider_keys_and_model_routing_api(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    runtime_store = RuntimeConfigStore(settings.runtime_config_path)
    mock_store = MockStore(settings.mock_state_path)
    app = create_app(
        runner=_DummyRunner(),  # type: ignore[arg-type]
        settings=settings,
        mock_store=mock_store,
        runtime_config_store=runtime_store,
        telegram_bot=_DummyBot(),  # type: ignore[arg-type]
    )

    with TestClient(app) as client:
        # 1. Save write-only provider keys + Ollama URL via PUT /api/settings
        put_settings = client.put(
            "/api/settings",
            json={
                "openai_api_key": "sk-openai-ui-secret",
                "google_api_key": "AIza-ui-secret",
                "anthropic_api_key": "sk-ant-ui-secret",
                "ollama_base_url": "http://host.docker.internal:11434",
            },
        )
        assert put_settings.status_code == 200
        body_text = put_settings.text
        for secret in (
            "sk-or-env-secret",
            "sk-openai-ui-secret",
            "AIza-ui-secret",
            "sk-ant-ui-secret",
        ):
            assert secret not in body_text
        data = put_settings.json()
        assert data["openrouter_api_key_configured"] is True
        assert data["openai_api_key_configured"] is True
        assert data["google_api_key_configured"] is True
        assert data["anthropic_api_key_configured"] is True
        assert data["ollama_base_url"] == "http://host.docker.internal:11434"

        # Clear one key explicitly
        clear_resp = client.put("/api/settings", json={"clear_openai_api_key": True})
        assert clear_resp.status_code == 200
        assert clear_resp.json()["openai_api_key_configured"] is False

        # 2. Update role routing via PUT /api/models
        base_models = client.get("/api/models").json()["models"]
        updated_models = dict(base_models)
        updated_models["writer"] = {
            "provider": "openrouter",
            "model": "google/gemini-2.5-pro",
            "temperature": 0.2,
            "max_tokens": 2000,
        }
        put_models = client.put("/api/models", json={"models": updated_models})
        assert put_models.status_code == 200
        mdata = put_models.json()
        assert mdata["models"]["writer"]["model"] == "google/gemini-2.5-pro"
        assert mdata["overridden_roles"] == ["writer"]
        assert "sk-or-env-secret" not in put_models.text

        # Reject invalid provider & unknown role
        bad_provider = client.put(
            "/api/models",
            json={"models": {"writer": {"provider": "invalid", "model": "foo"}}},
        )
        assert bad_provider.status_code == 400
        bad_role = client.put(
            "/api/models",
            json={"models": {"unknown_role": {"provider": "openrouter", "model": "foo"}}},
        )
        assert bad_role.status_code == 400

        # 3. Reset model overrides back to config/models.yaml
        reset_resp = client.post("/api/models/reset")
        assert reset_resp.status_code == 200
        assert reset_resp.json()["overridden_roles"] == []
        assert reset_resp.json()["models"]["writer"]["model"] == base_models["writer"]["model"]

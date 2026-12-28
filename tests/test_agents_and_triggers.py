"""Tests for webhooks and API discovery for the focused email_job_watch service."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from personal_agent.api.app import create_app
from personal_agent.config.runtime import RuntimeConfigStore
from personal_agent.config.settings import Settings
from personal_agent.runner import AgentRunner
from tests.fakes import FakeEmailClient


class _FakeStructuredLLM:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    def with_structured_output(self, _schema: Any) -> Any:
        raise NotImplementedError("Use JSON fallback in unit tests")

    async def ainvoke(self, _messages: Any) -> AIMessage:
        return AIMessage(content=json.dumps(self.payload))


def _build_client(tmp_path: Path):
    settings = Settings(
        openrouter_api_key="sk-or-test-secret",
        sqlite_db_path=str(tmp_path / "checkpoints.db"),
        runtime_config_path=str(tmp_path / "runtime_config.json"),
        models_config_path="config/models.yaml",
        profile_config_path="config/profile.yaml",
        scheduler_enabled=False,
        timezone="UTC",
    )
    runtime_store = RuntimeConfigStore(settings.runtime_config_path)
    llm = _FakeStructuredLLM({"decisions": []})
    runner = AgentRunner(
        settings=settings,
        email_client=FakeEmailClient(emails=[]),
        llm_factory=lambda _role: llm,
        runtime_config_store=runtime_store,
    )
    app = create_app(
        runner=runner,
        settings=settings,
        runtime_config_store=runtime_store,
    )
    return app, runtime_store


def test_root_returns_api_discovery_instead_of_html(tmp_path: Path) -> None:
    app, _ = _build_client(tmp_path)
    with TestClient(app) as client:
        resp = client.get("/")
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("application/json")
        body = resp.json()
        assert body["service"] == "personal-agent"
        assert body["graphs"] == ["email_job_watch"]


def test_webhooks_auth_and_validation(tmp_path: Path) -> None:
    app, runtime_store = _build_client(tmp_path)
    with TestClient(app) as client:
        runtime_store.update({"webhook_secret": "super-secret-webhook-token"})

        assert client.post("/api/webhooks/email_job_watch").status_code == 401
        assert (
            client.post(
                "/api/webhooks/email_job_watch",
                headers={"X-Webhook-Token": "wrong"},
            ).status_code
            == 401
        )
        ok_hook = client.post(
            "/api/webhooks/email_job_watch",
            headers={"X-Webhook-Token": "super-secret-webhook-token"},
            json={"message": "Triggered from external webhook."},
        )
        assert ok_hook.status_code == 200
        assert ok_hook.json()["source"] == "scheduler"
        assert ok_hook.json()["intent"] == "email_job_watch"

        for invalid in ("email_jobs", "jira_hours", "unknown"):
            assert (
                client.post(
                    f"/api/webhooks/{invalid}",
                    headers={"X-Webhook-Token": "super-secret-webhook-token"},
                ).status_code
                == 400
            )

        runtime_store.update({"clear_webhook_secret": True})
        assert client.post("/api/webhooks/email_job_watch").status_code == 200

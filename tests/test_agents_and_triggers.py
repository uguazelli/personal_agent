"""Tests for webhooks and trimmed API discovery after UI removal (Spec 008)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from personal_agent.api.app import create_app
from personal_agent.config.runtime import RuntimeConfigStore
from personal_agent.config.settings import Settings
from personal_agent.runner import AgentRunner
from tests.fakes import make_fake_clients
from tests.test_graphs import _make_llm_factory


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
    email_client, jobs_client, jira_client = make_fake_clients()
    runner = AgentRunner(
        settings=settings,
        email_client=email_client,
        jobs_client=jobs_client,
        jira_client=jira_client,
        llm_factory=_make_llm_factory(),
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
        assert resp.json()["service"] == "personal-agent"


def test_webhooks_auth_and_validation(tmp_path: Path) -> None:
    app, runtime_store = _build_client(tmp_path)
    with TestClient(app) as client:
        runtime_store.update({"webhook_secret": "super-secret-webhook-token"})

        # Webhook requires matching X-Webhook-Token when secret is configured
        assert client.post("/api/webhooks/email_jobs").status_code == 401
        assert (
            client.post(
                "/api/webhooks/email_jobs",
                headers={"X-Webhook-Token": "wrong"},
            ).status_code
            == 401
        )
        ok_hook = client.post(
            "/api/webhooks/email_jobs",
            headers={"X-Webhook-Token": "super-secret-webhook-token"},
            json={"message": "Triggered from external webhook."},
        )
        assert ok_hook.status_code == 200
        assert ok_hook.json()["source"] == "scheduler"
        assert ok_hook.json()["intent"] == "email_jobs"

        # Invalid task returns 400
        assert (
            client.post(
                "/api/webhooks/unknown",
                headers={"X-Webhook-Token": "super-secret-webhook-token"},
            ).status_code
            == 400
        )

        # Clearing secret allows unauthenticated calls again
        runtime_store.update({"clear_webhook_secret": True})
        assert client.post("/api/webhooks/jira_hours").status_code == 200

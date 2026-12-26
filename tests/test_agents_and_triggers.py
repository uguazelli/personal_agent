"""Tests for Spec 007: Minimalist Agents & Triggers UI, prompts, cron, and webhooks."""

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
    return app, settings


def test_minimalist_dashboard_html_removes_quick_triggers(tmp_path: Path) -> None:
    app, _ = _build_client(tmp_path)
    with TestClient(app) as client:
        html = client.get("/").text
        assert "Quick Triggers" not in html
        assert "btnTriggerEmail" not in html
        assert "btnTriggerJira" not in html
        assert "starter-grid" not in html
        assert 'data-nav="agents"' in html
        assert 'data-nav="triggers"' in html
        assert 'id="view-agents"' in html
        assert 'id="view-triggers"' in html
        assert 'id="agentsMasterList"' in html
        assert 'id="agentInspector"' in html
        assert 'id="triggersCardsList"' in html
        assert 'id="confirmDialog"' in html


def test_agents_api_prompts_tools_models_and_trace_override(tmp_path: Path) -> None:
    app, settings = _build_client(tmp_path)
    with TestClient(app) as client:
        resp = client.get("/api/agents")
        assert resp.status_code == 200
        assert settings.openrouter_api_key not in resp.text
        agents = {a["id"]: a for a in resp.json()["agents"]}
        assert set(agents.keys()) == {"supervisor", "direct_chat", "email_jobs", "jira_hours"}

        tool_names = {t["name"] for t in agents["direct_chat"]["tools"]}
        assert "list_unread_emails" in tool_names
        assert "list_assigned_jira_issues" in tool_names
        assert agents["email_jobs"]["hitl_gated"] is True

        # Update supervisor model and prompt override
        put_resp = client.put(
            "/api/agents/supervisor",
            json={
                "models": {
                    "supervisor": {
                        "provider": "openrouter",
                        "model": "anthropic/claude-3.5-haiku",
                        "temperature": 0.1,
                        "max_tokens": 256,
                    }
                },
                "prompts": {"supervisor": "Custom supervisor routing instruction."},
            },
        )
        assert put_resp.status_code == 200
        updated = {a["id"]: a for a in put_resp.json()["agents"]}["supervisor"]
        assert updated["model_roles"][0]["model"] == "anthropic/claude-3.5-haiku"
        assert updated["model_roles"][0]["overridden"] is True
        assert updated["prompts"][0]["content"] == "Custom supervisor routing instruction."
        assert updated["prompts"][0]["overridden"] is True

        # Run chat and verify execution trace records the overridden model label
        chat_resp = client.post("/api/chat", json={"message": "Check my inbox"})
        assert chat_resp.status_code == 200
        trace = chat_resp.json()["trace"]
        classify_step = next(step for step in trace if step["node"] == "classify_intent")
        assert classify_step["model"] == "openrouter:anthropic/claude-3.5-haiku"

        # Unknown agent / role errors
        assert client.put("/api/agents/missing", json={}).status_code == 404
        assert (
            client.put(
                "/api/agents/supervisor",
                json={"models": {"jira_planner": {"provider": "openrouter", "model": "x"}}},
            ).status_code
            == 400
        )

        # Reset supervisor overrides
        reset_resp = client.post("/api/agents/supervisor/reset")
        assert reset_resp.status_code == 200
        reset_sup = {a["id"]: a for a in reset_resp.json()["agents"]}["supervisor"]
        assert reset_sup["model_roles"][0]["overridden"] is False
        assert reset_sup["prompts"][0]["overridden"] is False


def test_triggers_cron_validation_and_webhooks(tmp_path: Path) -> None:
    app, _ = _build_client(tmp_path)
    with TestClient(app) as client:
        initial = client.get("/api/triggers")
        assert initial.status_code == 200
        body = initial.json()
        assert body["webhook_secret_configured"] is False
        assert len(body["triggers"]) == 2
        assert {w["path"] for w in body["webhooks"]} == {
            "/api/webhooks/email_jobs",
            "/api/webhooks/jira_hours",
        }

        # Invalid cron returns 400
        bad_cron = client.put(
            "/api/triggers",
            json={
                "triggers": [
                    {"id": "email_jobs_morning", "enabled": True, "cron": "not a cron"}
                ]
            },
        )
        assert bad_cron.status_code == 400

        # Valid cron update + per-trigger disable + write-only webhook secret
        save = client.put(
            "/api/triggers",
            json={
                "scheduler_enabled": True,
                "timezone": "UTC",
                "triggers": [
                    {
                        "id": "email_jobs_morning",
                        "enabled": True,
                        "cron": "0 10 * * mon-fri",
                        "prompt": "Check urgent recruiter emails first.",
                    },
                    {"id": "jira_hours_eod", "enabled": False, "cron": "30 17 * * mon-fri"},
                ],
                "webhook_secret": "super-secret-webhook-token",
            },
        )
        assert save.status_code == 200
        assert "super-secret-webhook-token" not in save.text
        saved = save.json()
        assert saved["webhook_secret_configured"] is True
        by_id = {t["id"]: t for t in saved["triggers"]}
        assert by_id["email_jobs_morning"]["cron"] == "0 10 * * mon-fri"
        assert by_id["email_jobs_morning"]["prompt"] == "Check urgent recruiter emails first."
        assert by_id["email_jobs_morning"]["next_run_time"] is not None
        assert by_id["jira_hours_eod"]["enabled"] is False
        assert by_id["jira_hours_eod"]["next_run_time"] is None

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
        cleared = client.put("/api/triggers", json={"clear_webhook_secret": True})
        assert cleared.status_code == 200
        assert cleared.json()["webhook_secret_configured"] is False
        assert client.post("/api/webhooks/jira_hours").status_code == 200

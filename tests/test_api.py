"""End-to-end API tests using FastAPI TestClient with injected stub runner."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from personal_agent.api.app import create_app
from personal_agent.config.settings import Settings
from personal_agent.integrations.mock import MockStore
from personal_agent.runner import AgentRunner
from tests.test_graphs import _make_llm_factory


def _build_test_client(tmp_path: Path):
    settings = Settings(
        openrouter_api_key="sk-or-test-secret-value",
        sqlite_db_path=str(tmp_path / "checkpoints.db"),
        mock_state_path=str(tmp_path / "mock_state.json"),
        models_config_path="config/models.yaml",
        profile_config_path="config/profile.yaml",
        scheduler_enabled=False,
        timezone="UTC",
    )
    store = MockStore(settings.mock_state_path)
    runner = AgentRunner(
        settings=settings,
        mock_store=store,
        llm_factory=_make_llm_factory(),
    )
    app = create_app(runner=runner, settings=settings, mock_store=store)
    return app, settings


def test_dashboard_models_and_mock_state_endpoints(tmp_path: Path) -> None:
    app, settings = _build_test_client(tmp_path)
    with TestClient(app) as client:
        # GET /
        dash = client.get("/")
        assert dash.status_code == 200
        assert "text/html" in dash.headers["content-type"]
        assert '<meta name="color-scheme" content="light dark"' in dash.text
        assert "/static/styles.css" in dash.text
        assert "/static/app.js" in dash.text

        # GET /static/styles.css and /static/app.js
        css_resp = client.get("/static/styles.css")
        assert css_resp.status_code == 200
        assert "text/css" in css_resp.headers["content-type"]
        assert "light-dark(" in css_resp.text

        js_resp = client.get("/static/app.js")
        assert js_resp.status_code == 200
        assert "javascript" in js_resp.headers["content-type"]
        assert "THEME_STORAGE_KEY" in js_resp.text

        # GET /api/models (must never leak API key value)
        models_resp = client.get("/api/models")
        assert models_resp.status_code == 200
        models_body = models_resp.json()
        assert settings.openrouter_api_key not in models_resp.text
        assert {"supervisor", "triage", "writer", "jira_planner", "chat"}.issubset(
            models_body["models"].keys()
        )
        assert models_body["scheduler"]["enabled"] is False
        assert models_body["api_keys_configured"]["openrouter"] is True

        # GET /api/mock-state
        state_resp = client.get("/api/mock-state")
        assert state_resp.status_code == 200
        initial_state = state_resp.json()
        assert len(initial_state["emails"]) >= 1
        assert initial_state["sent_emails"] == []

        # Trigger email_jobs, approve one email, verify reset clears it
        chat_resp = client.post("/api/chat", json={"message": "Check my inbox and jobs"})
        assert chat_resp.status_code == 200
        paused = chat_resp.json()
        assert paused["status"] == "waiting_approval"

        email_item = next(
            i for i in paused["pending_interrupt"]["items"] if i["kind"] == "email_reply"
        )
        resume_resp = client.post(
            f"/api/runs/{paused['thread_id']}/resume",
            json={"decision": {"items": [{"id": email_item["id"], "approved": True}]}},
        )
        assert resume_resp.status_code == 200
        assert resume_resp.json()["status"] == "completed"
        assert len(client.get("/api/mock-state").json()["sent_emails"]) == 1

        # POST /api/mock-state/reset
        reset_resp = client.post("/api/mock-state/reset")
        assert reset_resp.status_code == 200
        reset_state = reset_resp.json()
        assert reset_state["sent_emails"] == []
        assert reset_state["action_log"] == []


def test_chat_resume_runs_and_trigger_flow(tmp_path: Path) -> None:
    app, _ = _build_test_client(tmp_path)
    with TestClient(app) as client:
        # POST /api/chat -> waiting_approval
        chat_resp = client.post("/api/chat", json={"message": "Please check my emails and jobs"})
        assert chat_resp.status_code == 200
        run = chat_resp.json()
        thread_id = run["thread_id"]
        assert run["status"] == "waiting_approval"
        assert run["pending_interrupt"] is not None

        # GET /api/runs & GET /api/runs/{id}
        runs_resp = client.get("/api/runs")
        assert runs_resp.status_code == 200
        runs = runs_resp.json()
        assert any(r["thread_id"] == thread_id for r in runs)

        single_resp = client.get(f"/api/runs/{thread_id}")
        assert single_resp.status_code == 200
        assert single_resp.json()["status"] == "waiting_approval"

        # POST /api/runs/{id}/resume -> completed
        resumed_resp = client.post(
            f"/api/runs/{thread_id}/resume",
            json={"decision": {"approved": False}},
        )
        assert resumed_resp.status_code == 200
        assert resumed_resp.json()["status"] == "completed"

        # Resuming an already-completed run returns 400
        second_resume = client.post(
            f"/api/runs/{thread_id}/resume",
            json={"decision": {"approved": True}},
        )
        assert second_resume.status_code == 400

        # POST /api/trigger/email_jobs
        trig_resp = client.post("/api/trigger/email_jobs")
        assert trig_resp.status_code == 200
        trig_run = trig_resp.json()
        assert trig_run["source"] == "scheduler"
        assert trig_run["intent"] == "email_jobs"
        assert trig_run["status"] == "waiting_approval"


def test_invalid_task_and_unknown_thread_errors(tmp_path: Path) -> None:
    app, _ = _build_test_client(tmp_path)
    with TestClient(app) as client:
        bad_task = client.post("/api/trigger/not_a_real_task")
        assert bad_task.status_code == 400
        assert "detail" in bad_task.json()

        missing_get = client.get("/api/runs/does-not-exist")
        assert missing_get.status_code == 404
        assert "detail" in missing_get.json()

        missing_resume = client.post(
            "/api/runs/does-not-exist/resume",
            json={"decision": {"approved": True}},
        )
        assert missing_resume.status_code == 404
        assert "detail" in missing_resume.json()

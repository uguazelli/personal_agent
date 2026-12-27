"""End-to-end API tests using FastAPI TestClient with injected stub runner."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from personal_agent.api.app import create_app
from personal_agent.config.settings import Settings
from personal_agent.runner import AgentRunner
from tests.fakes import make_fake_clients
from tests.test_graphs import _make_llm_factory


def _build_test_client(tmp_path: Path):
    settings = Settings(
        openrouter_api_key="sk-or-test-secret-value",
        sqlite_db_path=str(tmp_path / "checkpoints.db"),
        models_config_path="config/models.yaml",
        profile_config_path="config/profile.yaml",
        scheduler_enabled=False,
        timezone="UTC",
    )
    email_client, jobs_client, jira_client = make_fake_clients()
    runner = AgentRunner(
        settings=settings,
        email_client=email_client,
        jobs_client=jobs_client,
        jira_client=jira_client,
        llm_factory=_make_llm_factory(),
    )
    app = create_app(runner=runner, settings=settings)
    return app, settings, email_client


def test_root_discovery_and_removed_ui_endpoints(tmp_path: Path) -> None:
    app, _settings, email_client = _build_test_client(tmp_path)
    with TestClient(app) as client:
        # GET / returns JSON discovery payload (custom static UI removed)
        root = client.get("/")
        assert root.status_code == 200
        assert root.headers["content-type"].startswith("application/json")
        root_body = root.json()
        assert root_body["docs_url"] == "/docs"
        assert root_body["langgraph_server_url"] == "http://127.0.0.1:2024"
        assert "supervisor" in root_body["graphs"]

        # Removed static UI and UI-only config APIs return 404
        for removed in (
            "/static/index.html",
            "/static/styles.css",
            "/static/app.js",
            "/api/models",
            "/api/agents",
            "/api/triggers",
            "/api/settings",
            "/api/mock-state",
        ):
            assert client.get(removed).status_code == 404
        assert client.post("/api/mock-state/reset").status_code == 404

        # GET /api/scheduler still works
        sched_resp = client.get("/api/scheduler")
        assert sched_resp.status_code == 200
        assert sched_resp.json()["enabled"] is False

        # Trigger email_jobs, approve one email, verify fake client recorded it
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
        assert len(email_client.sent_emails) == 1


def test_chat_resume_runs_and_trigger_flow(tmp_path: Path) -> None:
    app, _, _ = _build_test_client(tmp_path)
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
    app, _, _ = _build_test_client(tmp_path)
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

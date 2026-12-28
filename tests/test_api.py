"""End-to-end API tests using FastAPI TestClient with injected stub runner."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from personal_agent.api.app import create_app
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


def _build_test_client(tmp_path: Path):
    settings = Settings(
        openrouter_api_key="sk-or-test-secret-value",
        sqlite_db_path=str(tmp_path / "checkpoints.db"),
        runtime_config_path=str(tmp_path / "runtime_config.json"),
        models_config_path="config/models.yaml",
        profile_config_path="config/profile.yaml",
        scheduler_enabled=False,
        timezone="UTC",
    )
    email_client = FakeEmailClient()
    llm = _FakeStructuredLLM(
        {
            "decisions": [
                {
                    "email_id": "em-1",
                    "is_job_opportunity": True,
                    "company": "Acme Labs",
                    "role": "Senior Python & LangGraph Engineer",
                    "score": 90,
                    "reason": "Direct match for Python and LangGraph.",
                },
                {
                    "email_id": "em-2",
                    "is_job_opportunity": False,
                    "score": 0,
                    "reason": "Newsletter digest.",
                },
            ]
        }
    )
    runner = AgentRunner(
        settings=settings,
        email_client=email_client,
        llm_factory=lambda _role: llm,
    )
    app = create_app(runner=runner, settings=settings)
    return app


def test_root_discovery_and_removed_endpoints(tmp_path: Path) -> None:
    app = _build_test_client(tmp_path)
    with TestClient(app) as client:
        root = client.get("/")
        assert root.status_code == 200
        assert root.headers["content-type"].startswith("application/json")
        root_body = root.json()
        assert root_body["docs_url"] == "/docs"
        assert root_body["langgraph_server_url"] == "http://127.0.0.1:2024"
        assert root_body["graphs"] == ["email_job_watch"]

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
        assert client.post("/api/chat", json={"message": "hi"}).status_code == 404
        assert (
            client.post("/api/runs/abc/resume", json={"decision": {"approved": True}}).status_code
            == 404
        )

        sched_resp = client.get("/api/scheduler")
        assert sched_resp.status_code == 200
        assert sched_resp.json()["enabled"] is False


def test_trigger_watch_runs_and_dedup(tmp_path: Path) -> None:
    app = _build_test_client(tmp_path)
    with TestClient(app) as client:
        first_resp = client.post("/api/trigger/email_job_watch")
        assert first_resp.status_code == 200
        first = first_resp.json()
        thread_id = first["thread_id"]
        assert first["status"] == "completed"
        assert first["source"] == "scheduler"
        assert first["intent"] == "email_job_watch"
        assert first["should_notify"] is True
        assert len(first["opportunities"]) == 1
        assert first["opportunities"][0]["company"] == "Acme Labs"

        runs_resp = client.get("/api/runs")
        assert runs_resp.status_code == 200
        assert any(r["thread_id"] == thread_id for r in runs_resp.json())

        single_resp = client.get(f"/api/runs/{thread_id}")
        assert single_resp.status_code == 200
        assert single_resp.json()["intent"] == "email_job_watch"

        # Second trigger skips already-seen emails
        second_resp = client.post("/api/trigger/email_job_watch")
        assert second_resp.status_code == 200
        second = second_resp.json()
        assert second["should_notify"] is False
        assert second["opportunities"] == []


def test_invalid_task_and_unknown_thread_errors(tmp_path: Path) -> None:
    app = _build_test_client(tmp_path)
    with TestClient(app) as client:
        for bad_task in ("email_jobs", "jira_hours", "not_a_real_task"):
            resp = client.post(f"/api/trigger/{bad_task}")
            assert resp.status_code == 400
            assert "detail" in resp.json()

        missing_get = client.get("/api/runs/does-not-exist")
        assert missing_get.status_code == 404
        assert "detail" in missing_get.json()

"""End-to-end API tests using FastAPI TestClient with injected stub runner."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from personal_agent.api.app import _redact_secrets, create_app
from personal_agent.config.settings import Settings
from personal_agent.graphs.email_job_watch import build_email_job_watch_graph
from tests.fakes import FakeEmailClient, FakeStructuredLLM


def _build_test_client(tmp_path: Path):
    settings = Settings(
        openrouter_api_key="sk-or-test-secret-value",
        sqlite_db_path=str(tmp_path / "notified_emails.db"),
        models_config_path="config/models.yaml",
        profile_config_path="config/profile.yaml",
        scheduler_enabled=False,
        timezone="UTC",
    )
    llm = FakeStructuredLLM(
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
    graph = build_email_job_watch_graph(
        email_client=FakeEmailClient(),
        llm_factory=lambda _role: llm,
        settings=settings,
    )
    return create_app(graph=graph, settings=settings)


def test_root_discovery_and_scheduler(tmp_path: Path) -> None:
    app = _build_test_client(tmp_path)
    with TestClient(app) as client:
        root = client.get("/")
        assert root.status_code == 200
        assert root.headers["content-type"].startswith("application/json")
        root_body = root.json()
        assert root_body["service"] == "personal-agent"
        assert root_body["docs_url"] == "/docs"
        assert root_body["langgraph_server_url"] == "http://127.0.0.1:2024"
        assert root_body["graphs"] == ["email_job_watch"]

        sched_resp = client.get("/api/scheduler")
        assert sched_resp.status_code == 200
        assert sched_resp.json()["enabled"] is False


def test_trigger_watch_and_dedup(tmp_path: Path) -> None:
    app = _build_test_client(tmp_path)
    with TestClient(app) as client:
        first_resp = client.post("/api/trigger/email_job_watch")
        assert first_resp.status_code == 200
        first = first_resp.json()
        assert first["source"] == "api"
        assert first["should_notify"] is True
        assert len(first["opportunities"]) == 1
        assert first["opportunities"][0]["company"] == "Acme Labs"

        # Second trigger skips already-seen emails
        second_resp = client.post("/api/trigger/email_job_watch")
        assert second_resp.status_code == 200
        second = second_resp.json()
        assert second["should_notify"] is False
        assert second["opportunities"] == []


def test_redact_secrets_covers_active_credentials() -> None:
    settings = Settings(
        openrouter_api_key="sk-or-secret",
        telegram_bot_token="123456:tg-secret",
        imap_password="imap-app-password",
    )
    leaked = "err key=sk-or-secret tg=123456:tg-secret imap=imap-app-password"
    redacted = _redact_secrets(leaked, settings)
    assert "sk-or-secret" not in redacted
    assert "123456:tg-secret" not in redacted
    assert "imap-app-password" not in redacted
    assert redacted.count("[REDACTED]") == 3

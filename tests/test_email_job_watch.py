"""Deterministic offline tests for the Email Job Opportunity Watcher & IMAP adapter."""

from __future__ import annotations

import json
from email.message import EmailMessage as MimeEmail
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from personal_agent.config.settings import Settings
from personal_agent.graphs.email_job_watch import build_email_job_watch_graph
from personal_agent.integrations.base import EmailDraft, EmailMessage
from personal_agent.integrations.imap_email import (
    ImapEmailClient,
    _parse_mime_message,
    build_default_email_client,
)
from personal_agent.integrations.unconfigured import (
    IntegrationNotConfiguredError,
    UnconfiguredEmailClient,
)
from personal_agent.runner import AgentRunner
from personal_agent.scheduler import JOB_SPECS, AgentScheduler
from personal_agent.telegram_bot import format_job_opportunities_html
from tests.fakes import FakeEmailClient, FakeJiraClient, FakeJobsClient


class _FakeStructuredLLM:
    """Stub LLM compatible with `invoke_structured`."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.calls = 0

    def with_structured_output(self, _schema: Any) -> Any:
        raise NotImplementedError("Use JSON fallback in unit tests")

    async def ainvoke(self, _messages: Any) -> AIMessage:
        self.calls += 1
        return AIMessage(content=json.dumps(self.payload))


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        sqlite_db_path=str(tmp_path / "checkpoints.db"),
        runtime_config_path=str(tmp_path / "runtime_config.json"),
        models_config_path="config/models.yaml",
        profile_config_path="config/profile.yaml",
        scheduler_enabled=False,
        timezone="America/Sao_Paulo",
        imap_host="",
        imap_username="",
        imap_password="",
    )


async def test_empty_inbox_skips_llm_and_stays_silent(tmp_path: Path) -> None:
    email_client = FakeEmailClient(emails=[])
    llm = _FakeStructuredLLM({"decisions": []})
    graph = build_email_job_watch_graph(
        email_client=email_client,
        llm_factory=lambda _role: llm,
        settings=_make_settings(tmp_path),
    )

    result = await graph.ainvoke({"source": "scheduler"})

    assert llm.calls == 0
    assert result["should_notify"] is False
    assert result["opportunities"] == []


async def test_non_job_emails_mark_seen_and_stay_silent(tmp_path: Path) -> None:
    emails = [
        EmailMessage(
            id="msg-news-1",
            sender="digest@news.example",
            subject="Weekly Newsletter",
            body="Top articles this week.",
            received_at="2026-12-27T07:00:00-03:00",
        )
    ]
    seen: set[str] = set()
    llm = _FakeStructuredLLM(
        {
            "decisions": [
                {
                    "email_id": "msg-news-1",
                    "is_job_opportunity": False,
                    "company": "",
                    "role": "",
                    "score": 0,
                    "reason": "Newsletter digest, not a job opportunity.",
                }
            ]
        }
    )
    graph = build_email_job_watch_graph(
        email_client=FakeEmailClient(emails=emails),
        llm_factory=lambda _role: llm,
        settings=_make_settings(tmp_path),
        is_seen=lambda eid: eid in seen,
        mark_seen=lambda eids: seen.update(eids),
    )

    first = await graph.ainvoke({"source": "scheduler"})
    assert llm.calls == 1
    assert first["should_notify"] is False
    assert first["opportunities"] == []
    assert "msg-news-1" in seen

    second = await graph.ainvoke({"source": "scheduler"})
    assert llm.calls == 1  # skipped on second run
    assert second["should_notify"] is False


async def test_runner_persists_seen_emails_and_notifies_once(tmp_path: Path) -> None:
    emails = [
        EmailMessage(
            id="msg-job-1",
            sender="Jane <jane@acme.example>",
            subject="Staff AI Engineer Role (Remote)",
            body="We are hiring a Staff AI Engineer using Python and LangGraph.",
            received_at="2026-12-27T07:00:00-03:00",
        ),
        EmailMessage(
            id="msg-spam-1",
            sender="promo@shop.example",
            subject="50% off winter sale",
            body="Limited time offer.",
            received_at="2026-12-27T06:55:00-03:00",
        ),
    ]
    llm = _FakeStructuredLLM(
        {
            "decisions": [
                {
                    "email_id": "msg-job-1",
                    "is_job_opportunity": True,
                    "company": "Acme Labs",
                    "role": "Staff AI Engineer",
                    "score": 92,
                    "reason": "Direct match for Python, LangGraph, and remote work.",
                },
                {
                    "email_id": "msg-spam-1",
                    "is_job_opportunity": False,
                    "score": 0,
                    "reason": "Marketing promotion.",
                },
            ]
        }
    )
    settings = _make_settings(tmp_path)
    runner = AgentRunner(
        settings=settings,
        email_client=FakeEmailClient(emails=emails),
        jobs_client=FakeJobsClient(),
        jira_client=FakeJiraClient(),
        llm_factory=lambda _role: llm,
    )
    await runner.startup()
    try:
        first = await runner.trigger_scheduled("email_job_watch")
        assert first["should_notify"] is True
        assert len(first["opportunities"]) == 1
        opp = first["opportunities"][0]
        assert opp["company"] == "Acme Labs"
        assert opp["role"] == "Staff AI Engineer"
        assert opp["score"] == 92
        assert "Staff AI Engineer" in first["assistant_message"]

        # Second run sees the persisted SQLite records and skips LLM entirely.
        second = await runner.trigger_scheduled("email_job_watch")
        assert second["should_notify"] is False
        assert second["opportunities"] == []
        assert llm.calls == 1
    finally:
        await runner.shutdown()


def test_format_job_opportunities_html_escapes_and_formats() -> None:
    run = {
        "opportunities": [
            {
                "role": "Senior AI Engineer <Remote>",
                "company": "Acme & Co",
                "score": 92,
                "sender": "Jane Doe <jane@acme.example>",
                "subject": "Opportunity: Python & LangGraph",
                "reason": "Strong match with LangGraph & FastAPI.",
            },
            {
                "role": "Backend Engineer",
                "company": "Beta Corp",
                "score": 68,
                "sender": "hr@beta.example",
                "subject": "Open role",
                "reason": "Good fit for Python backend skills.",
            },
        ]
    }
    rendered = format_job_opportunities_html(run)
    assert "<b>New Job Opportunities</b>" in rendered
    assert "2 matches" in rendered
    assert "🔥 Strong Match" in rendered
    assert "92/100" in rendered
    assert "✨ Good Match" in rendered
    assert "68/100" in rendered
    assert "Acme &amp; Co" in rendered
    assert "&lt;Remote&gt;" in rendered
    assert "Jane Doe &lt;jane@acme.example&gt;" in rendered
    assert "<Remote>" not in rendered


async def test_scheduler_spec_3x_daily_and_suppresses_silent_notify(tmp_path: Path) -> None:
    spec = next(s for s in JOB_SPECS if s["id"] == "email_job_watch_3x")
    assert spec["task"] == "email_job_watch"
    assert spec["cron"] == "0 7,11,16 * * *"
    assert spec["enabled"] is True

    notified: list[dict[str, Any]] = []

    class _StubRunner:
        def __init__(self, should_notify: bool) -> None:
            self.should_notify = should_notify

        async def trigger_scheduled(
            self, task: str, *, prompt: str | None = None
        ) -> dict[str, Any]:
            return {
                "intent": task,
                "should_notify": self.should_notify,
                "assistant_message": "ok",
                "prompt": prompt,
            }

    async def _on_complete(run: dict[str, Any]) -> None:
        notified.append(run)

    silent_scheduler = AgentScheduler(
        runner=_StubRunner(should_notify=False),
        settings=_make_settings(tmp_path),
        on_run_complete=_on_complete,
    )
    await silent_scheduler._run_job("email_job_watch_3x", "email_job_watch")
    assert notified == []

    alert_scheduler = AgentScheduler(
        runner=_StubRunner(should_notify=True),
        settings=_make_settings(tmp_path),
        on_run_complete=_on_complete,
    )
    await alert_scheduler._run_job("email_job_watch_3x", "email_job_watch")
    assert len(notified) == 1


def test_parse_mime_message_and_html_fallback() -> None:
    mime = MimeEmail()
    mime["Message-ID"] = "<abc-123@acme.example>"
    mime["From"] = "Recruiter <recruiter@acme.example>"
    mime["Subject"] = "Senior Python Role"
    mime["Date"] = "Sun, 27 Dec 2026 07:00:00 -0300"
    mime.set_content("<html><body><p>Hello <b>world</b>!</p></body></html>", subtype="html")

    parsed = _parse_mime_message(mime.as_bytes(), fallback_id="imap-1")
    assert parsed.id == "<abc-123@acme.example>"
    assert parsed.sender == "Recruiter <recruiter@acme.example>"
    assert parsed.subject == "Senior Python Role"
    assert "Hello world !" in parsed.body


def test_imap_client_factory_and_read_only_guard(tmp_path: Path) -> None:
    empty_settings = _make_settings(tmp_path)
    assert isinstance(build_default_email_client(empty_settings), UnconfiguredEmailClient)

    configured = empty_settings.model_copy(
        update={
            "imap_host": "imap.example.com",
            "imap_username": "me@example.com",
            "imap_password": "app-password",
            "imap_lookback_days": 3,
        }
    )
    client = build_default_email_client(configured)
    assert isinstance(client, ImapEmailClient)
    assert client.lookback_days == 3

    draft = EmailDraft(email_id="1", to="a@b.com", subject="Hi", body="Hello")
    with pytest.raises(IntegrationNotConfiguredError):
        client.create_draft(draft)
    with pytest.raises(IntegrationNotConfiguredError):
        client.send_email(draft)

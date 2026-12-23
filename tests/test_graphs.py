"""Tests for supervisor routing, email/jobs and Jira subgraphs, guardrails, and runner."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from personal_agent.config.settings import Settings
from personal_agent.integrations.mock import MockStore
from personal_agent.runner import AgentRunner


class _StructuredRunnable:
    """Minimal runnable mimicking `llm.with_structured_output(schema)`."""

    def __init__(self, handler: Callable[[Any], Any]) -> None:
        self._handler = handler

    async def ainvoke(self, messages: Any, **_kwargs: Any) -> Any:
        return self._handler(messages)


class StubLLM:
    """Deterministic fake LLM requiring no network access or API keys."""

    def __init__(
        self,
        *,
        structured_handler: Callable[[type[Any], Any], Any] | None = None,
        text_handler: Callable[[Any], str] | None = None,
    ) -> None:
        self._structured_handler = structured_handler
        self._text_handler = text_handler

    def with_structured_output(self, schema: type[Any]) -> _StructuredRunnable:
        if self._structured_handler is None:
            raise AssertionError(f"Unexpected structured call for {schema.__name__}")
        return _StructuredRunnable(lambda messages: self._structured_handler(schema, messages))

    async def ainvoke(self, messages: Any, **_kwargs: Any) -> AIMessage:
        if self._text_handler is None:
            raise AssertionError("Unexpected direct ainvoke call on StubLLM")
        return AIMessage(content=self._text_handler(messages))


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        openrouter_api_key="",
        sqlite_db_path=str(tmp_path / "checkpoints.db"),
        mock_state_path=str(tmp_path / "mock_state.json"),
        models_config_path="config/models.yaml",
        profile_config_path="config/profile.yaml",
        scheduler_enabled=False,
        timezone="UTC",
    )


def _extract_last_json(messages: Any) -> dict[str, Any]:
    for msg in reversed(list(messages)):
        content = getattr(msg, "content", "")
        if isinstance(content, str):
            try:
                parsed = json.loads(content)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                return parsed
    return {}


def _make_llm_factory(
    *,
    route_fn: Callable[[str], str] | None = None,
    jira_entries_fn: Callable[[dict[str, Any]], list[dict[str, Any]]] | None = None,
    chat_reply: str = "Hello from stub chat!",
) -> Callable[[str], StubLLM]:
    def factory(role: str) -> StubLLM:
        if role == "supervisor":
            def handle_supervisor(schema: type[Any], messages: Any) -> Any:
                last_text = str(getattr(messages[-1], "content", "")).lower()
                if route_fn is not None:
                    intent = route_fn(last_text)
                elif "jira" in last_text or "hours" in last_text or "worklog" in last_text:
                    intent = "jira_hours"
                elif "email" in last_text or "job" in last_text or "inbox" in last_text:
                    intent = "email_jobs"
                else:
                    intent = "direct_chat"
                return schema(intent=intent, reasoning=f"matched {intent}")

            return StubLLM(structured_handler=handle_supervisor)

        if role == "triage":
            def handle_triage(schema: type[Any], messages: Any) -> Any:
                payload = _extract_last_json(messages)
                emails = payload.get("unread_emails", [])
                jobs = payload.get("job_listings", [])
                email_decisions = []
                for idx, email in enumerate(emails):
                    email_decisions.append(
                        {
                            "email_id": str(email["id"]),
                            "classification": "reply" if idx == 0 else "ignore",
                            "reason": "Needs reply" if idx == 0 else "Low priority",
                            "priority": "high" if idx == 0 else "low",
                        }
                    )
                job_decisions = []
                for idx, job in enumerate(jobs):
                    job_decisions.append(
                        {
                            "job_id": str(job["id"]),
                            "score": 92 if idx == 0 else 45,
                            "recommended": idx == 0,
                            "reason": "Strong fit" if idx == 0 else "Weak match",
                        }
                    )
                return schema(emails=email_decisions, jobs=job_decisions)

            return StubLLM(structured_handler=handle_triage)

        if role == "writer":
            def handle_writer(schema: type[Any], messages: Any) -> Any:
                payload = _extract_last_json(messages)
                email_drafts = [
                    {
                        "email_id": str(item["email"]["id"]),
                        "to": item["email"]["sender"],
                        "subject": f"Re: {item['email']['subject']}",
                        "body": "Original draft reply body.",
                        "rationale": "Polite response",
                    }
                    for item in payload.get("actionable_emails", [])
                ]
                job_drafts = [
                    {
                        "job_id": str(item["job"]["id"]),
                        "company": item["job"]["company"],
                        "title": item["job"]["title"],
                        "cover_note": "Original cover note.",
                        "rationale": "Tailored note",
                    }
                    for item in payload.get("recommended_jobs", [])
                ]
                return schema(email_drafts=email_drafts, job_drafts=job_drafts)

            return StubLLM(structured_handler=handle_writer)

        if role == "jira_planner":
            def handle_jira(schema: type[Any], messages: Any) -> Any:
                payload = _extract_last_json(messages)
                if jira_entries_fn is not None:
                    entries = jira_entries_fn(payload)
                else:
                    issues = payload.get("assigned_issues", [])
                    first_key = issues[0]["key"]
                    entries = [
                        {
                            "issue_key": first_key,
                            "hours": 4.0,
                            "comment": "Implemented API feature",
                        }
                    ]
                return schema(entries=entries, summary="Proposed worklog entries")

            return StubLLM(structured_handler=handle_jira)

        if role == "chat":
            return StubLLM(text_handler=lambda _messages: chat_reply)

        raise AssertionError(f"Unexpected role requested: {role}")

    return factory


@pytest.mark.asyncio
async def test_supervisor_routes_to_direct_chat(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    store = MockStore(settings.mock_state_path)
    runner = AgentRunner(
        settings=settings,
        mock_store=store,
        llm_factory=_make_llm_factory(chat_reply="Hi there!"),
    )
    await runner.startup()
    try:
        res = await runner.start_run("Tell me a quick greeting")
        assert res["status"] == "completed"
        assert res["intent"] == "direct_chat"
        assert res["source"] == "user"
        assert res["assistant_message"] == "Hi there!"
        assert res["pending_interrupt"] is None
        nodes = [t["node"] for t in res["trace"]]
        assert "classify_intent" in nodes
        assert "direct_chat" in nodes
    finally:
        await runner.shutdown()


@pytest.mark.asyncio
async def test_email_jobs_partial_approval_and_full_rejection(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    store = MockStore(settings.mock_state_path)
    runner = AgentRunner(
        settings=settings,
        mock_store=store,
        llm_factory=_make_llm_factory(),
    )
    await runner.startup()
    try:
        # 1) Partial approval: approve ONLY the email reply (with edit), reject job application.
        paused = await runner.start_run("Check my email inbox and matching jobs")
        assert paused["status"] == "waiting_approval"
        assert paused["intent"] == "email_jobs"
        intr = paused["pending_interrupt"]
        assert intr is not None
        assert intr["type"] == "email_jobs_approval"
        items = intr["items"]
        email_item = next(i for i in items if i["kind"] == "email_reply")
        job_item = next(i for i in items if i["kind"] == "job_application")

        resumed = await runner.resume_run(
            paused["thread_id"],
            {
                "items": [
                    {"id": email_item["id"], "approved": True, "body": "Edited reply body."},
                    {"id": job_item["id"], "approved": False},
                ]
            },
        )
        assert resumed["status"] == "completed"
        assert resumed["pending_interrupt"] is None

        state = store.load()
        assert len(state["sent_emails"]) == 1
        assert state["sent_emails"][0]["body"] == "Edited reply body."
        assert state["applications"] == []

        # 2) Full rejection: zero additional side effects.
        paused2 = await runner.start_run("Check emails and jobs again")
        assert paused2["status"] == "waiting_approval"
        rejected = await runner.resume_run(paused2["thread_id"], {"approved": False})
        assert rejected["status"] == "completed"
        assert "rejected" in rejected["assistant_message"].lower()

        state2 = store.load()
        assert len(state2["sent_emails"]) == 1
        assert state2["applications"] == []
    finally:
        await runner.shutdown()


@pytest.mark.asyncio
async def test_jira_guardrails_and_edited_resume(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    store = MockStore(settings.mock_state_path)

    def bad_and_over_target_entries(payload: dict[str, Any]) -> list[dict[str, Any]]:
        valid_key = payload["assigned_issues"][0]["key"]
        return [
            {"issue_key": "INVALID-999", "hours": 2.0, "comment": "Bogus ticket"},
            {"issue_key": valid_key, "hours": -1.5, "comment": "Negative hours"},
            {"issue_key": valid_key, "hours": 10.0, "comment": "Exceeds daily target"},
        ]

    runner = AgentRunner(
        settings=settings,
        mock_store=store,
        llm_factory=_make_llm_factory(jira_entries_fn=bad_and_over_target_entries),
    )
    await runner.startup()
    try:
        paused = await runner.start_run("Log my Jira hours for today")
        assert paused["status"] == "waiting_approval"
        assert paused["intent"] == "jira_hours"

        intr = paused["pending_interrupt"]
        assert intr is not None
        assert intr["type"] == "jira_worklog_approval"
        warnings_text = " ".join(intr["warnings"]).lower()
        assert "invalid-999" in warnings_text
        assert "non-positive" in warnings_text or "-1.5" in warnings_text
        assert "exceeds daily target" in warnings_text

        # Only the valid-key positive-hour row should remain in entries.
        assert len(intr["entries"]) == 1
        kept = intr["entries"][0]
        assert kept["issue_key"] != "INVALID-999"

        resumed = await runner.resume_run(
            paused["thread_id"],
            {
                "approved": True,
                "entries": [
                    {
                        "issue_key": kept["issue_key"],
                        "hours": 6.5,
                        "comment": "Edited worklog comment",
                        "date": intr["date"],
                    }
                ],
            },
        )
        assert resumed["status"] == "completed"
        assert resumed["pending_interrupt"] is None

        worklogs = store.load()["worklogs"]
        assert len(worklogs) == 1
        assert worklogs[0]["issue_key"] == kept["issue_key"]
        assert worklogs[0]["hours"] == 6.5
        assert worklogs[0]["comment"] == "Edited worklog comment"
    finally:
        await runner.shutdown()


@pytest.mark.asyncio
async def test_trigger_scheduled_email_jobs_and_jira_hours(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    store = MockStore(settings.mock_state_path)
    runner = AgentRunner(
        settings=settings,
        mock_store=store,
        llm_factory=_make_llm_factory(),
    )
    await runner.startup()
    try:
        email_run = await runner.trigger_scheduled("email_jobs")
        assert email_run["source"] == "scheduler"
        assert email_run["intent"] == "email_jobs"
        assert email_run["status"] == "waiting_approval"
        assert email_run["pending_interrupt"]["type"] == "email_jobs_approval"

        jira_run = await runner.trigger_scheduled("jira_hours")
        assert jira_run["source"] == "scheduler"
        assert jira_run["intent"] == "jira_hours"
        assert jira_run["status"] == "waiting_approval"
        assert jira_run["pending_interrupt"]["type"] == "jira_worklog_approval"

        runs = await runner.list_runs()
        assert len(runs) == 2
        fetched = await runner.get_run(email_run["thread_id"])
        assert fetched is not None
        assert fetched["thread_id"] == email_run["thread_id"]
    finally:
        await runner.shutdown()

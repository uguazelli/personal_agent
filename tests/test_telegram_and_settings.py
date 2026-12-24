"""Deterministic tests for RuntimeConfigStore, /api/settings, and TelegramBotService."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from personal_agent.api.app import create_app
from personal_agent.config.runtime import RuntimeConfigStore, parse_allowed_user_ids
from personal_agent.config.settings import Settings
from personal_agent.integrations.mock import MockStore
from personal_agent.telegram_bot import TelegramBotService, format_approval_message


class FakeRunner:
    """Minimal in-memory runner stub for API and Telegram tests."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.runs: dict[str, dict[str, Any]] = {}

    async def startup(self) -> None:
        pass

    async def shutdown(self) -> None:
        pass

    async def start_run(
        self,
        message: str,
        thread_id: str | None = None,
        source: str = "user",
    ) -> dict[str, Any]:
        tid = thread_id or "thread-tg-1234567890"
        run = {
            "thread_id": tid,
            "status": "waiting_approval",
            "source": source,
            "intent": "jira_hours",
            "assistant_message": f"Draft ready for: {message}",
            "trace": [],
            "pending_interrupt": {
                "type": "jira_worklog_approval",
                "summary": "1 Jira entry waiting.",
                "date": "2026-12-24",
                "warnings": [],
                "entries": [
                    {
                        "id": "wl:1:PLAT-101",
                        "issue_key": "PLAT-101",
                        "hours": 4.0,
                        "comment": "Built feature",
                        "date": "2026-12-24",
                    }
                ],
            },
            "updated_at": "2026-12-24T10:00:00+00:00",
        }
        self.calls.append(("start_run", (message, source)))
        self.runs[tid] = run
        return run

    async def resume_run(self, thread_id: str, decision: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(("resume_run", (thread_id, decision)))
        run = dict(self.runs[thread_id])
        run["status"] = "completed"
        run["pending_interrupt"] = None
        run["assistant_message"] = (
            "Logged 4.0h." if decision.get("approved") else "Proposal rejected."
        )
        self.runs[thread_id] = run
        return run

    async def trigger_scheduled(self, task: str) -> dict[str, Any]:
        self.calls.append(("trigger_scheduled", task))
        return await self.start_run(f"scheduled:{task}", source="scheduler")

    async def list_runs(self) -> list[dict[str, Any]]:
        return list(self.runs.values())

    async def get_run(self, thread_id: str) -> dict[str, Any] | None:
        return self.runs.get(thread_id)


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        openrouter_api_key="sk-openrouter-secret-value",
        telegram_enabled=False,
        telegram_bot_token="123456:env-secret-token",
        telegram_allowed_user_ids="",
        sqlite_db_path=str(tmp_path / "checkpoints.db"),
        mock_state_path=str(tmp_path / "mock_state.json"),
        runtime_config_path=str(tmp_path / "runtime_config.json"),
    )


def test_parse_allowed_user_ids_and_validation() -> None:
    assert parse_allowed_user_ids("") == ()
    assert parse_allowed_user_ids("123, 456, 123") == (123, 456)
    with pytest.raises(ValueError, match="Invalid Telegram user ID"):
        parse_allowed_user_ids("123,not-an-id")


def test_runtime_config_store_write_only_secrets(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    store = RuntimeConfigStore(settings.runtime_config_path)

    initial_public = store.public_view(settings)
    assert initial_public["telegram_bot_token_configured"] is True
    assert initial_public["openrouter_api_key_configured"] is True
    assert "env-secret-token" not in str(initial_public)
    assert "sk-openrouter-secret-value" not in str(initial_public)

    # Updating non-secret fields preserves existing token; blank token keeps existing.
    store.update(
        {
            "telegram_enabled": True,
            "telegram_bot_token": "   ",
            "telegram_allowed_user_ids": "111, 222",
        }
    )
    resolved = store.resolve(settings)
    assert resolved.telegram_enabled is True
    assert resolved.telegram_bot_token == "123456:env-secret-token"
    assert resolved.allowed_user_ids == (111, 222)

    # Explicit clear removes the secret.
    store.update({"clear_telegram_bot_token": True})
    assert store.resolve(settings).telegram_bot_token == ""
    assert store.public_view(settings)["telegram_bot_token_configured"] is False


def test_settings_api_endpoints_never_leak_secrets(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    runtime_store = RuntimeConfigStore(settings.runtime_config_path)
    mock_store = MockStore(settings.mock_state_path)
    runner = FakeRunner()

    restarts = 0

    class FakeBot:
        async def start(self) -> None:
            pass

        async def stop(self) -> None:
            pass

        async def restart(self) -> None:
            nonlocal restarts
            restarts += 1

        async def notify_run(self, _run: dict[str, Any]) -> None:
            pass

        def status(self) -> dict[str, Any]:
            cfg = runtime_store.resolve(settings)
            return {
                "enabled": cfg.telegram_enabled,
                "running": False,
                "configured": bool(cfg.telegram_bot_token and cfg.allowed_user_ids),
                "token_configured": bool(cfg.telegram_bot_token),
                "allowed_user_count": len(cfg.allowed_user_ids),
                "last_error": None,
            }

    app = create_app(
        runner=runner,  # type: ignore[arg-type]
        settings=settings,
        mock_store=mock_store,
        runtime_config_store=runtime_store,
        telegram_bot=FakeBot(),  # type: ignore[arg-type]
    )

    with TestClient(app) as client:
        resp = client.get("/api/settings")
        assert resp.status_code == 200
        assert "env-secret-token" not in resp.text
        assert "sk-openrouter-secret-value" not in resp.text
        assert resp.json()["telegram_bot_token_configured"] is True

        put_resp = client.put(
            "/api/settings",
            json={
                "telegram_enabled": True,
                "telegram_bot_token": "999:super-secret-new-token",
                "telegram_allowed_user_ids": "42,99",
            },
        )
        assert put_resp.status_code == 200
        assert "999:super-secret-new-token" not in put_resp.text
        assert put_resp.json()["telegram_allowed_user_count"] == 2
        assert restarts == 1

        bad_resp = client.put(
            "/api/settings",
            json={"telegram_allowed_user_ids": "abc"},
        )
        assert bad_resp.status_code == 400
        assert "999:super-secret-new-token" not in bad_resp.text


@pytest.mark.asyncio
async def test_telegram_allowlist_chat_and_inline_approval(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    runtime_store = RuntimeConfigStore(settings.runtime_config_path)
    runner = FakeRunner()
    bot = TelegramBotService(
        runner=runner,
        config_provider=lambda: runtime_store.resolve(settings),
    )

    # Empty allowlist fails closed.
    assert bot._is_authorized(42) is False

    runtime_store.update({"telegram_allowed_user_ids": "42"})
    assert bot._is_authorized(42) is True
    assert bot._is_authorized(99) is False

    replies: list[str] = []

    class FakeMessage:
        def __init__(self, text: str) -> None:
            self.text = text

        async def reply_text(self, text: str, reply_markup: Any = None) -> None:
            replies.append(text)

    # Unauthorized user rejected without calling runner.
    unauth_update = SimpleNamespace(
        effective_user=SimpleNamespace(id=99),
        effective_message=FakeMessage("hi"),
    )
    await bot._on_text(unauth_update, None)
    assert replies[-1] == "Unauthorized."
    assert runner.calls == []

    # Authorized user starts a run via Telegram.
    auth_update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        effective_message=FakeMessage("Log my Jira hours"),
    )
    await bot._on_text(auth_update, None)
    assert runner.calls[0] == ("start_run", ("Log my Jira hours", "telegram"))
    assert "Approval Needed" in replies[-1]

    # Inline button tap resumes the exact paused thread.
    edited: list[str] = []

    class FakeQuery:
        def __init__(self, data: str) -> None:
            self.data = data

        async def answer(self, _text: str = "", show_alert: bool = False) -> None:
            pass

        async def edit_message_text(self, text: str, reply_markup: Any = None) -> None:
            edited.append(text)

    short_id = "thread-tg-1234567890"[:16]
    callback_update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        callback_query=FakeQuery(f"approve:{short_id}"),
    )
    await bot._on_callback(callback_update, None)
    assert runner.calls[1] == ("resume_run", ("thread-tg-1234567890", {"approved": True}))
    assert "Approved" in edited[-1]


def test_format_approval_message_email_and_jira() -> None:
    email_run = {
        "pending_interrupt": {
            "type": "email_jobs_approval",
            "summary": "1 email and 1 job ready.",
            "items": [
                {
                    "kind": "email_reply",
                    "to": "alice@example.com",
                    "subject": "Re: Hello",
                    "body": "Thanks for reaching out!",
                },
                {
                    "kind": "job_application",
                    "title": "Senior AI Engineer",
                    "company": "Acme",
                    "cover_note": "Strong Python/LangGraph match.",
                },
            ],
        }
    }
    text = format_approval_message(email_run)
    assert "alice@example.com" in text
    assert "Senior AI Engineer" in text

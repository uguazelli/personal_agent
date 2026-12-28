"""Deterministic tests for RuntimeConfigStore and TelegramBotService."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from personal_agent.config.runtime import RuntimeConfigStore, parse_allowed_user_ids
from personal_agent.config.settings import Settings
from personal_agent.telegram_bot import TELEGRAM_COMMANDS, TelegramBotService


class FakeRunner:
    """Minimal in-memory runner stub for Telegram tests."""

    def __init__(self, *, should_notify: bool = True) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.should_notify = should_notify

    async def trigger_scheduled(self, task: str = "email_job_watch") -> dict[str, Any]:
        self.calls.append(("trigger_scheduled", task))
        opportunities = (
            [
                {
                    "role": "Senior AI Engineer",
                    "company": "Acme Labs",
                    "score": 91,
                    "sender": "recruiter@acme.example",
                    "subject": "Senior AI Engineer (Remote)",
                    "reason": "Strong Python and LangGraph match.",
                }
            ]
            if self.should_notify
            else []
        )
        return {
            "thread_id": "watch-123",
            "status": "completed",
            "source": "scheduler",
            "intent": task,
            "should_notify": self.should_notify,
            "opportunities": opportunities,
            "assistant_message": "Checked inbox; no new opportunities.",
        }


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        openrouter_api_key="sk-openrouter-secret-value",
        telegram_enabled=False,
        telegram_bot_token="123456:env-secret-token",
        telegram_allowed_user_ids="",
        sqlite_db_path=str(tmp_path / "checkpoints.db"),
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

    store.update({"clear_telegram_bot_token": True})
    assert store.resolve(settings).telegram_bot_token == ""
    assert store.public_view(settings)["telegram_bot_token_configured"] is False


@pytest.mark.asyncio
async def test_telegram_allowlist_and_scan_job_emails_command(tmp_path: Path) -> None:
    assert [cmd for cmd, _ in TELEGRAM_COMMANDS] == ["scan_job_emails", "help"]

    settings = _make_settings(tmp_path)
    runtime_store = RuntimeConfigStore(settings.runtime_config_path)
    runner = FakeRunner(should_notify=True)
    bot = TelegramBotService(
        runner=runner,
        config_provider=lambda: runtime_store.resolve(settings),
    )

    # Empty allowlist fails closed.
    assert bot._is_authorized(42) is False

    runtime_store.update({"telegram_allowed_user_ids": "42"})
    assert bot._is_authorized(42) is True
    assert bot._is_authorized(99) is False

    replies: list[tuple[str, str | None]] = []

    class FakeMessage:
        async def reply_text(self, text: str, parse_mode: str | None = None) -> None:
            replies.append((text, parse_mode))

    # Unauthorized user rejected without calling runner.
    unauth_update = SimpleNamespace(
        effective_user=SimpleNamespace(id=99),
        effective_message=FakeMessage(),
    )
    await bot._cmd_help(unauth_update, None)
    assert replies[-1][0].startswith("Unauthorized.")
    await bot._cmd_scan_job_emails(unauth_update, None)
    assert replies[-1] == ("Unauthorized.", None)
    assert runner.calls == []

    # Authorized user sees the command list in /help.
    auth_update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        effective_message=FakeMessage(),
    )
    await bot._cmd_help(auth_update, None)
    help_text, _ = replies[-1]
    assert "/scan_job_emails" in help_text
    assert "/help" in help_text

    # Authorized user triggers email_job_watch and receives HTML alert.
    await bot._cmd_scan_job_emails(auth_update, None)
    assert runner.calls == [("trigger_scheduled", "email_job_watch")]
    text, parse_mode = replies[-1]
    assert parse_mode == "HTML"
    assert "Senior AI Engineer" in text
    assert "Acme Labs" in text


@pytest.mark.asyncio
async def test_telegram_notify_run_silent_when_empty(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    runtime_store = RuntimeConfigStore(settings.runtime_config_path)
    runtime_store.update({"telegram_allowed_user_ids": "42"})

    sent: list[dict[str, Any]] = []

    class FakeBot:
        async def send_message(self, **kwargs: Any) -> None:
            sent.append(kwargs)

    bot = TelegramBotService(
        runner=FakeRunner(),
        config_provider=lambda: runtime_store.resolve(settings),
    )
    bot._running = True
    bot._app = SimpleNamespace(bot=FakeBot())

    await bot.notify_run({"intent": "email_job_watch", "should_notify": False, "opportunities": []})
    assert sent == []

    await bot.notify_run(
        {
            "intent": "email_job_watch",
            "should_notify": True,
            "opportunities": [
                {
                    "role": "Staff Python Engineer",
                    "company": "Beta Co",
                    "score": 88,
                    "sender": "hr@beta.example",
                    "subject": "Role",
                    "reason": "Great fit.",
                }
            ],
        }
    )
    assert len(sent) == 1
    assert sent[0]["chat_id"] == 42
    assert sent[0]["parse_mode"] == "HTML"
    assert "Staff Python Engineer" in sent[0]["text"]

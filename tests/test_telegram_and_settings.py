"""Deterministic tests for TelegramBotService and allowed user ID parsing."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from personal_agent.config.settings import Settings, parse_allowed_user_ids
from personal_agent.telegram_bot import TELEGRAM_COMMANDS, TelegramBotService


class FakeRunner:
    """Minimal in-memory runner stub for Telegram tests."""

    def __init__(self, *, should_notify: bool = True) -> None:
        self.calls: list[tuple[str, str]] = []
        self.should_notify = should_notify

    async def run_watch(self, *, source: str = "user") -> dict[str, Any]:
        self.calls.append(("run_watch", source))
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
            "source": source,
            "should_notify": self.should_notify,
            "opportunities": opportunities,
            "assistant_message": "Checked inbox; no new opportunities.",
        }


def _make_settings(tmp_path: Path, *, allowed_user_ids: str = "") -> Settings:
    return Settings(
        openrouter_api_key="sk-openrouter-secret-value",
        telegram_enabled=False,
        telegram_bot_token="123456:env-secret-token",
        telegram_allowed_user_ids=allowed_user_ids,
        sqlite_db_path=str(tmp_path / "checkpoints.db"),
    )


def test_parse_allowed_user_ids_and_validation() -> None:
    assert parse_allowed_user_ids("") == ()
    assert parse_allowed_user_ids("123, 456, 123") == (123, 456)
    with pytest.raises(ValueError, match="Invalid Telegram user ID"):
        parse_allowed_user_ids("123,not-an-id")


@pytest.mark.asyncio
async def test_telegram_allowlist_and_scan_job_emails_command(tmp_path: Path) -> None:
    assert [cmd for cmd, _ in TELEGRAM_COMMANDS] == ["scan_job_emails", "help"]

    # Empty allowlist fails closed.
    empty_bot = TelegramBotService(runner=FakeRunner(), settings=_make_settings(tmp_path))
    assert empty_bot._is_authorized(42) is False

    runner = FakeRunner(should_notify=True)
    bot = TelegramBotService(
        runner=runner,
        settings=_make_settings(tmp_path, allowed_user_ids="42"),
    )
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
    assert runner.calls == [("run_watch", "telegram")]
    text, parse_mode = replies[-1]
    assert parse_mode == "HTML"
    assert "Senior AI Engineer" in text
    assert "Acme Labs" in text


@pytest.mark.asyncio
async def test_telegram_notify_run_silent_when_empty(tmp_path: Path) -> None:
    sent: list[dict[str, Any]] = []

    class FakeBot:
        async def send_message(self, **kwargs: Any) -> None:
            sent.append(kwargs)

    bot = TelegramBotService(
        runner=FakeRunner(),
        settings=_make_settings(tmp_path, allowed_user_ids="42"),
    )
    bot._running = True
    bot._app = SimpleNamespace(bot=FakeBot())

    await bot.notify_run({"should_notify": False, "opportunities": []})
    assert sent == []

    await bot.notify_run(
        {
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

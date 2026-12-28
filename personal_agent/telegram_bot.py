"""Single-file Telegram long-polling entry point sharing `AgentRunner`.

LangGraph concepts taught in this module:
- **Multi-Channel Entry Point**: Telegram calls the exact same `AgentRunner`
  (`trigger_scheduled("email_job_watch")`) as FastAPI and APScheduler without
  modifying the graph or any node.
- **Silent-When-Empty Alerts**: Scheduled watcher notifications skip sending
  when `should_notify` is False so your phone only pings on real job leads.
- **Fail-Closed Security**: Every incoming command checks
  `effective_user.id in allowed_user_ids`. An empty allowlist denies everyone
  until configured.
"""

from __future__ import annotations

import html
import logging
from collections.abc import Callable
from typing import Any

from personal_agent.config.runtime import EffectiveRuntimeConfig

logger = logging.getLogger(__name__)

TELEGRAM_MAX_LEN = 4000

TELEGRAM_COMMANDS: tuple[tuple[str, str], ...] = (
    ("scan_job_emails", "Scan recent emails for job opportunities"),
    ("help", "Show available commands"),
)


class TelegramBotService:
    """Manages a `python-telegram-bot` polling bot tied to `AgentRunner`."""

    def __init__(
        self,
        runner: Any,
        config_provider: Callable[[], EffectiveRuntimeConfig],
    ) -> None:
        self.runner = runner
        self.config_provider = config_provider
        self._app: Any | None = None
        self._running = False
        self._last_error: str | None = None

    def _current_config(self) -> EffectiveRuntimeConfig:
        return self.config_provider()

    def _is_authorized(self, user_id: int | None) -> bool:
        """Fail-closed allowlist check."""
        if user_id is None:
            return False
        allowed = self._current_config().allowed_user_ids
        if not allowed:
            logger.warning("Telegram allowlist is empty; denying user_id=%s", user_id)
            return False
        return user_id in allowed

    async def start(self) -> None:
        """Start Telegram polling when enabled, token is set, and allowlist is non-empty."""
        cfg = self._current_config()
        self._last_error = None

        if not cfg.telegram_enabled:
            logger.info("Telegram bot disabled; skipping start")
            return
        if not cfg.telegram_bot_token:
            self._last_error = "Missing TELEGRAM_BOT_TOKEN."
            logger.warning("Telegram bot enabled but token is missing")
            return
        if not cfg.allowed_user_ids:
            self._last_error = "Missing TELEGRAM_ALLOWED_USER_IDS (fail-closed)."
            logger.warning("Telegram bot enabled but allowlist is empty")
            return
        if self._running:
            return

        try:
            from telegram import BotCommand
            from telegram.ext import Application, CommandHandler

            application = Application.builder().token(cfg.telegram_bot_token).build()
            application.add_handler(CommandHandler(["start", "help"], self._cmd_help))
            application.add_handler(
                CommandHandler("scan_job_emails", self._cmd_scan_job_emails)
            )

            await application.initialize()
            try:
                await application.bot.set_my_commands(
                    [BotCommand(cmd, desc) for cmd, desc in TELEGRAM_COMMANDS]
                )
            except Exception:
                logger.warning("Failed to register Telegram command menu", exc_info=True)
            await application.start()
            await application.updater.start_polling(drop_pending_updates=True)

            self._app = application
            self._running = True
            logger.info(
                "Telegram bot started (allowed_users=%d)",
                len(cfg.allowed_user_ids),
            )
        except Exception as exc:
            self._last_error = _redact_token(str(exc), cfg.telegram_bot_token)
            self._app = None
            self._running = False
            logger.exception("Failed to start Telegram bot: %s", self._last_error)

    async def stop(self) -> None:
        """Stop polling gracefully if running."""
        if self._app is None:
            self._running = False
            return
        app = self._app
        self._app = None
        self._running = False
        try:
            if app.updater is not None and app.updater.running:
                await app.updater.stop()
            if app.running:
                await app.stop()
            await app.shutdown()
            logger.info("Telegram bot stopped")
        except Exception:
            logger.exception("Error while stopping Telegram bot")

    async def restart(self) -> None:
        """Reload the Telegram bot with the latest effective runtime configuration."""
        await self.stop()
        await self.start()

    def status(self) -> dict[str, Any]:
        """Return a secret-free status snapshot."""
        cfg = self._current_config()
        return {
            "enabled": cfg.telegram_enabled,
            "running": self._running,
            "configured": bool(cfg.telegram_bot_token and cfg.allowed_user_ids),
            "token_configured": bool(cfg.telegram_bot_token),
            "allowed_user_count": len(cfg.allowed_user_ids),
            "last_error": self._last_error,
        }

    async def notify_run(self, run: dict[str, Any]) -> None:
        """Push detected job opportunities to all allowed users (silent when empty)."""
        if not self._running or self._app is None:
            return
        if not run.get("should_notify"):
            return
        cfg = self._current_config()
        text, parse_mode = self._render_run_message_with_mode(run)
        for user_id in cfg.allowed_user_ids:
            try:
                kwargs: dict[str, Any] = {
                    "chat_id": user_id,
                    "text": text,
                }
                if parse_mode is not None:
                    kwargs["parse_mode"] = parse_mode
                await self._app.bot.send_message(**kwargs)
            except Exception:
                logger.exception("Failed to notify Telegram user_id=%s", user_id)

    def _render_run_message_with_mode(
        self,
        run: dict[str, Any],
    ) -> tuple[str, str | None]:
        """Format a run dict as Telegram text plus optional parse mode."""
        if run.get("opportunities"):
            return format_job_opportunities_html(run), "HTML"
        msg = str(run.get("assistant_message") or "Run completed.")
        return _truncate(msg), None

    async def _reply_run(self, update: Any, run: dict[str, Any]) -> None:
        text, parse_mode = self._render_run_message_with_mode(run)
        kwargs: dict[str, Any] = {"text": text}
        if parse_mode is not None:
            kwargs["parse_mode"] = parse_mode
        await update.effective_message.reply_text(**kwargs)

    async def _cmd_help(self, update: Any, _context: Any) -> None:
        user_id = update.effective_user.id if update.effective_user else None
        if not self._is_authorized(user_id):
            await update.effective_message.reply_text(
                f"Unauthorized. Your Telegram user ID is {user_id}."
            )
            return
        commands_text = "\n".join(f"/{cmd} — {desc}" for cmd, desc in TELEGRAM_COMMANDS)
        await update.effective_message.reply_text(
            "Personal Agent (Email Job Watch) is ready.\n\n"
            "Commands:\n"
            f"{commands_text}\n\n"
            "Automatic alerts run 3x/day (07:00, 11:00, 16:00) and stay silent "
            "when no new job opportunities are found."
        )

    async def _cmd_scan_job_emails(self, update: Any, _context: Any) -> None:
        user_id = update.effective_user.id if update.effective_user else None
        if not self._is_authorized(user_id):
            await update.effective_message.reply_text("Unauthorized.")
            return
        run = await self.runner.trigger_scheduled("email_job_watch")
        await self._reply_run(update, run)


def format_job_opportunities_html(run: dict[str, Any]) -> str:
    """Render detected job opportunities as a clean, scannable Telegram HTML card."""
    opportunities = list(run.get("opportunities") or [])
    count = len(opportunities)
    title_label = "New Job Opportunity" if count == 1 else "New Job Opportunities"
    badge_label = "1 match" if count == 1 else f"{count} matches"

    divider = "━━━━━━━━━━━━━━━━━━"
    blocks = [f"💼 <b>{title_label}</b>  ·  <code>{badge_label}</code>"]

    for item in opportunities:
        raw_score = int(item.get("score") or 0)
        score = max(0, min(100, raw_score))
        filled = round(score / 10)
        bar = "▰" * filled + "▱" * (10 - filled)
        if score >= 85:
            tier = "🔥 Strong Match"
        elif score >= 65:
            tier = "✨ Good Match"
        else:
            tier = "👀 Worth a Look"

        role = html.escape(str(item.get("role") or item.get("subject") or "Role unspecified"))
        company = html.escape(str(item.get("company") or "Company not specified"))
        sender = html.escape(str(item.get("sender") or ""))
        subject = html.escape(str(item.get("subject") or ""))
        reason = html.escape(str(item.get("reason") or ""))

        card_lines = [
            divider,
            f"{tier}  ·  <b>{score}/100</b>  <code>{bar}</code>",
            f"<b>{role}</b>",
            f"🏢 {company}",
        ]
        meta_lines: list[str] = []
        if sender:
            meta_lines.append(f"<i>From:</i> {sender}")
        if subject:
            meta_lines.append(f"<i>Subject:</i> {subject}")
        if reason:
            meta_lines.append(f"<i>Why:</i> {reason}")
        if meta_lines:
            card_lines.append("")
            card_lines.extend(meta_lines)
        blocks.append("\n".join(card_lines))

    blocks.append(divider)
    return _truncate("\n\n".join(blocks))


def _truncate(text: str, limit: int = TELEGRAM_MAX_LEN) -> str:
    if len(text) <= limit:
        return text
    return f"{text[: limit - 3]}..."


def _redact_token(text: str, token: str) -> str:
    if token and len(token) >= 4:
        return text.replace(token, "[REDACTED]")
    return text

"""Single-file Telegram long-polling entry point sharing `AgentRunner`.

LangGraph concepts taught in this module:
- **Multi-Channel Entry Point**: Telegram calls the exact same `AgentRunner`
  methods (`start_run`, `resume_run`, `trigger_scheduled`) as FastAPI without
  modifying any graph, node, or tool.
- **Mobile HITL Approvals**: Paused `interrupt()` payloads are rendered as
  messages with inline `Approve` / `Reject` buttons. Tapping a button invokes
  `runner.resume_run(thread_id, decision)` even hours later or after a restart
  thanks to SQLite checkpointing.
- **Fail-Closed Security**: Every incoming command, message, and callback
  checks `effective_user.id in allowed_user_ids`. An empty allowlist denies
  everyone until configured.
"""

from __future__ import annotations

import html
import logging
from collections.abc import Callable
from typing import Any

from personal_agent.config.runtime import EffectiveRuntimeConfig

logger = logging.getLogger(__name__)

TELEGRAM_MAX_LEN = 4000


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
        self._callback_threads: dict[str, str] = {}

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

    def _register_callback_thread(self, thread_id: str) -> str:
        """Map a short token (<= 16 chars) to `thread_id` for 64-byte callback_data."""
        short_id = thread_id[:16]
        self._callback_threads[short_id] = thread_id
        return short_id

    async def _resolve_thread_id(self, short_id: str) -> str | None:
        """Resolve callback token from memory or fallback to SQLite run metadata."""
        cached = self._callback_threads.get(short_id)
        if cached:
            return cached
        for run in await self.runner.list_runs():
            tid = str(run.get("thread_id", ""))
            if tid.startswith(short_id):
                self._callback_threads[short_id] = tid
                return tid
        return None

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
            from telegram.ext import (
                Application,
                CallbackQueryHandler,
                CommandHandler,
                MessageHandler,
                filters,
            )

            application = Application.builder().token(cfg.telegram_bot_token).build()
            application.add_handler(CommandHandler(["start", "help"], self._cmd_help))
            application.add_handler(CommandHandler("emails", self._cmd_emails))
            application.add_handler(CommandHandler("watch", self._cmd_watch))
            application.add_handler(CommandHandler("jira", self._cmd_jira))
            application.add_handler(CommandHandler("pending", self._cmd_pending))
            application.add_handler(CallbackQueryHandler(self._on_callback))
            application.add_handler(
                MessageHandler(filters.TEXT & ~filters.COMMAND, self._on_text)
            )

            await application.initialize()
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
        """Return a secret-free status snapshot for `/api/settings` and the UI."""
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
        """Push a scheduled run result (or approval card) to all allowed users."""
        if not self._running or self._app is None:
            return
        if run.get("intent") == "email_job_watch" and not run.get("should_notify"):
            return
        cfg = self._current_config()
        text, reply_markup, parse_mode = self._render_run_message_with_mode(run)
        for user_id in cfg.allowed_user_ids:
            try:
                kwargs: dict[str, Any] = {
                    "chat_id": user_id,
                    "text": text,
                    "reply_markup": reply_markup,
                }
                if parse_mode is not None:
                    kwargs["parse_mode"] = parse_mode
                await self._app.bot.send_message(**kwargs)
            except Exception:
                logger.exception("Failed to notify Telegram user_id=%s", user_id)

    def _render_run_message(self, run: dict[str, Any]) -> tuple[str, Any | None]:
        """Format a run dict as Telegram text plus optional Approve/Reject keyboard."""
        text, reply_markup, _ = self._render_run_message_with_mode(run)
        return text, reply_markup

    def _render_run_message_with_mode(
        self,
        run: dict[str, Any],
    ) -> tuple[str, Any | None, str | None]:
        """Format a run dict as Telegram text, optional keyboard, and parse mode."""
        if run.get("status") == "waiting_approval" and run.get("pending_interrupt"):
            text = format_approval_message(run)
            short_id = self._register_callback_thread(str(run["thread_id"]))
            keyboard = _build_approval_keyboard(short_id)
            return text, keyboard, None
        if run.get("intent") == "email_job_watch" and run.get("opportunities"):
            return format_job_opportunities_html(run), None, "HTML"
        msg = str(run.get("assistant_message") or "Run completed.")
        return _truncate(msg), None, None

    async def _reply_run(self, update: Any, run: dict[str, Any]) -> None:
        text, reply_markup, parse_mode = self._render_run_message_with_mode(run)
        kwargs: dict[str, Any] = {
            "text": text,
            "reply_markup": reply_markup,
        }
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
        await update.effective_message.reply_text(
            "Personal Agent is ready.\n\n"
            "Commands:\n"
            "/emails — Check emails & job leads\n"
            "/watch — Scan unread emails for job opportunities\n"
            "/jira — Propose today's Jira worklogs\n"
            "/pending — Show items waiting for approval\n"
            "Or send any message to chat with the supervisor."
        )

    async def _cmd_emails(self, update: Any, _context: Any) -> None:
        user_id = update.effective_user.id if update.effective_user else None
        if not self._is_authorized(user_id):
            await update.effective_message.reply_text("Unauthorized.")
            return
        run = await self.runner.trigger_scheduled("email_jobs")
        await self._reply_run(update, run)

    async def _cmd_watch(self, update: Any, _context: Any) -> None:
        user_id = update.effective_user.id if update.effective_user else None
        if not self._is_authorized(user_id):
            await update.effective_message.reply_text("Unauthorized.")
            return
        run = await self.runner.trigger_scheduled("email_job_watch")
        await self._reply_run(update, run)

    async def _cmd_jira(self, update: Any, _context: Any) -> None:
        user_id = update.effective_user.id if update.effective_user else None
        if not self._is_authorized(user_id):
            await update.effective_message.reply_text("Unauthorized.")
            return
        run = await self.runner.trigger_scheduled("jira_hours")
        await self._reply_run(update, run)

    async def _cmd_pending(self, update: Any, _context: Any) -> None:
        user_id = update.effective_user.id if update.effective_user else None
        if not self._is_authorized(user_id):
            await update.effective_message.reply_text("Unauthorized.")
            return
        waiting = [
            r
            for r in await self.runner.list_runs()
            if r.get("status") == "waiting_approval"
        ]
        if not waiting:
            await update.effective_message.reply_text("No pending approvals right now.")
            return
        for run in waiting[:5]:
            await self._reply_run(update, run)

    async def _on_text(self, update: Any, _context: Any) -> None:
        user_id = update.effective_user.id if update.effective_user else None
        if not self._is_authorized(user_id):
            await update.effective_message.reply_text("Unauthorized.")
            return
        text = (update.effective_message.text or "").strip()
        if not text:
            return
        run = await self.runner.start_run(message=text, source="telegram")
        await self._reply_run(update, run)

    async def _on_callback(self, update: Any, _context: Any) -> None:
        query = update.callback_query
        if query is None:
            return
        user_id = update.effective_user.id if update.effective_user else None
        if not self._is_authorized(user_id):
            await query.answer("Unauthorized.", show_alert=True)
            return

        data = str(query.data or "")
        if ":" not in data:
            await query.answer("Invalid action.", show_alert=True)
            return

        action, short_id = data.split(":", 1)
        if action not in ("approve", "reject"):
            await query.answer("Unknown action.", show_alert=True)
            return

        thread_id = await self._resolve_thread_id(short_id)
        if not thread_id:
            await query.answer("Approval thread not found.", show_alert=True)
            return

        approved = action == "approve"
        await query.answer("Processing decision...")
        try:
            resumed = await self.runner.resume_run(thread_id, {"approved": approved})
            status_label = "Approved" if approved else "Rejected"
            msg = f"{status_label}\n\n{resumed.get('assistant_message', 'Done.')}"
            await query.edit_message_text(text=_truncate(msg), reply_markup=None)
        except (KeyError, ValueError) as exc:
            await query.edit_message_text(text=_truncate(f"Could not resume: {exc}"))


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


def format_approval_message(run: dict[str, Any]) -> str:
    """Format a paused HITL run into a concise, readable Telegram message."""
    intr = run.get("pending_interrupt") or {}
    intr_type = intr.get("type", "approval")
    lines = [
        f"Approval Needed ({intr_type})",
        str(intr.get("summary") or run.get("assistant_message") or "Review pending actions."),
    ]

    if intr_type == "email_jobs_approval":
        for item in intr.get("items") or []:
            if item.get("kind") == "email_reply":
                lines.append(f"\n• Email Reply -> {item.get('to')}: {item.get('subject')}")
                lines.append(f"  {str(item.get('body', ''))[:240]}")
            else:
                lines.append(f"\n• Job Application -> {item.get('title')} @ {item.get('company')}")
                lines.append(f"  {str(item.get('cover_note', ''))[:240]}")
    elif intr_type == "jira_worklog_approval":
        for warning in intr.get("warnings") or []:
            lines.append(f"\nWarning: {warning}")
        for entry in intr.get("entries") or []:
            lines.append(
                f"\n• {entry.get('issue_key')}: {entry.get('hours')}h — {entry.get('comment')}"
            )

    return _truncate("\n".join(lines))


def _build_approval_keyboard(short_id: str) -> Any | None:
    """Build Approve/Reject inline buttons when python-telegram-bot is installed."""
    try:
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup

        return InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("Approve", callback_data=f"approve:{short_id}"),
                    InlineKeyboardButton("Reject", callback_data=f"reject:{short_id}"),
                ]
            ]
        )
    except ImportError:
        return None


def _truncate(text: str, limit: int = TELEGRAM_MAX_LEN) -> str:
    if len(text) <= limit:
        return text
    return f"{text[: limit - 3]}..."


def _redact_token(text: str, token: str) -> str:
    if token and len(token) >= 4:
        return text.replace(token, "[REDACTED]")
    return text

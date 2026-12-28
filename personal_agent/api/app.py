"""FastAPI backend exposing triggers, webhooks, and scheduler status."""

from __future__ import annotations

import hmac
import logging
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from personal_agent.config.settings import Settings, get_settings
from personal_agent.runner import AgentRunner
from personal_agent.scheduler import AgentScheduler
from personal_agent.telegram_bot import TelegramBotService

logger = logging.getLogger(__name__)

VALID_TASKS: tuple[Literal["email_job_watch"], ...] = ("email_job_watch",)


def _redact_secrets(text: str, settings: Settings) -> str:
    """Ensure API key / token values never appear in error messages or responses."""
    sanitized = text
    for secret in (
        settings.openrouter_api_key,
        settings.google_api_key,
        settings.anthropic_api_key,
        settings.openai_api_key,
        settings.telegram_bot_token,
        settings.webhook_secret,
    ):
        if secret and len(secret) >= 4:
            sanitized = sanitized.replace(secret, "[REDACTED]")
    return sanitized


def create_app(
    runner: AgentRunner | None = None,
    settings: Settings | None = None,
    telegram_bot: TelegramBotService | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance.

    Accepts injected ``runner``, ``settings``, and ``telegram_bot`` for
    deterministic testing.
    """
    resolved_settings = settings or get_settings()
    resolved_runner = runner or AgentRunner(settings=resolved_settings)
    resolved_telegram_bot = telegram_bot or TelegramBotService(
        runner=resolved_runner,
        settings=resolved_settings,
    )
    scheduler = AgentScheduler(
        runner=resolved_runner,
        settings=resolved_settings,
        on_run_complete=resolved_telegram_bot.notify_run,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await resolved_runner.startup()
        scheduler.start()
        await resolved_telegram_bot.start()
        try:
            yield
        finally:
            await resolved_telegram_bot.stop()
            scheduler.stop()
            await resolved_runner.shutdown()

    api = FastAPI(
        title="Personal Agent — Email Job Watch",
        description="Focused LangGraph Email Job Opportunity Watcher with Telegram alerts.",
        version="0.1.0",
        lifespan=lifespan,
    )

    api.state.settings = resolved_settings
    api.state.runner = resolved_runner
    api.state.scheduler = scheduler
    api.state.telegram_bot = resolved_telegram_bot

    @api.exception_handler(Exception)
    async def unhandled_exception_handler(
        _request: Request, exc: Exception
    ) -> JSONResponse:
        logger.exception("Unhandled API error: %s", _redact_secrets(str(exc), resolved_settings))
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error."},
        )

    @api.get("/")
    async def root() -> dict[str, Any]:
        return {
            "service": "personal-agent",
            "docs_url": "/docs",
            "langgraph_server_url": "http://127.0.0.1:2024",
            "studio_url": "https://smith.langchain.com/studio/?baseUrl=http://127.0.0.1:2024",
            "graphs": ["email_job_watch"],
        }

    @api.post("/api/trigger/{task}")
    async def trigger_watch(task: str) -> dict[str, Any]:
        if task not in VALID_TASKS:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid task {task!r}. Expected one of: {', '.join(VALID_TASKS)}.",
            )
        return await resolved_runner.run_watch(source="api")

    @api.post("/api/webhooks/{task}")
    async def trigger_webhook(
        task: str,
        x_webhook_token: str | None = Header(default=None, alias="X-Webhook-Token"),
    ) -> dict[str, Any]:
        if task not in VALID_TASKS:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid task {task!r}. Expected one of: {', '.join(VALID_TASKS)}.",
            )
        if resolved_settings.webhook_secret:
            provided = (x_webhook_token or "").strip()
            if not provided or not hmac.compare_digest(provided, resolved_settings.webhook_secret):
                raise HTTPException(status_code=401, detail="Invalid or missing webhook token.")
        return await resolved_runner.run_watch(source="webhook")

    @api.get("/api/scheduler")
    async def get_scheduler_status() -> dict[str, Any]:
        return scheduler.status()

    return api


app = create_app()

"""FastAPI backend exposing trigger and scheduler status endpoints."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from personal_agent.config.settings import Settings, get_settings
from personal_agent.graphs.email_job_watch import build_email_job_watch_graph
from personal_agent.scheduler import AgentScheduler
from personal_agent.telegram_bot import TelegramBotService

logger = logging.getLogger(__name__)


def _redact_secrets(text: str, settings: Settings) -> str:
    """Ensure API key / token / password values never appear in logs or errors."""
    sanitized = text
    for secret in (
        settings.openrouter_api_key,
        settings.telegram_bot_token,
        settings.imap_password,
    ):
        if secret and len(secret) >= 4:
            sanitized = sanitized.replace(secret, "[REDACTED]")
    return sanitized


def create_app(
    graph: Any | None = None,
    settings: Settings | None = None,
    telegram_bot: TelegramBotService | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance.

    Accepts injected ``graph``, ``settings``, and ``telegram_bot`` for
    deterministic testing.
    """
    resolved_settings = settings or get_settings()
    resolved_graph = graph or build_email_job_watch_graph(settings=resolved_settings)
    resolved_telegram_bot = telegram_bot or TelegramBotService(
        graph=resolved_graph,
        settings=resolved_settings,
    )
    scheduler = AgentScheduler(
        graph=resolved_graph,
        settings=resolved_settings,
        on_run_complete=resolved_telegram_bot.notify_run,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        scheduler.start()
        await resolved_telegram_bot.start()
        try:
            yield
        finally:
            await resolved_telegram_bot.stop()
            scheduler.stop()

    api = FastAPI(
        title="Personal Agent — Email Job Watch",
        description="Focused LangGraph Email Job Opportunity Watcher with Telegram alerts.",
        version="0.1.0",
        lifespan=lifespan,
    )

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

    @api.post("/api/trigger/email_job_watch")
    async def trigger_watch() -> dict[str, Any]:
        result = await resolved_graph.ainvoke({})
        return {
            "source": "api",
            "should_notify": bool(result.get("should_notify", False)),
            "opportunities": list(result.get("opportunities") or []),
            "assistant_message": str(result.get("assistant_message") or ""),
            "trace": list(result.get("trace") or []),
        }

    @api.get("/api/scheduler")
    async def get_scheduler_status() -> dict[str, Any]:
        return scheduler.status()

    return api


app = create_app()

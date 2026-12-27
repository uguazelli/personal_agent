"""FastAPI backend exposing chat, HITL approvals, runs, webhooks, and scheduler."""

from __future__ import annotations

import hmac
import logging
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from personal_agent.config.runtime import RuntimeConfigStore
from personal_agent.config.settings import Settings, get_settings
from personal_agent.runner import AgentRunner
from personal_agent.scheduler import AgentScheduler
from personal_agent.telegram_bot import TelegramBotService

logger = logging.getLogger(__name__)

VALID_TASKS: tuple[Literal["email_jobs", "email_job_watch", "jira_hours"], ...] = (
    "email_jobs",
    "email_job_watch",
    "jira_hours",
)


class ChatRequest(BaseModel):
    """Payload for starting or continuing a supervisor conversation."""

    message: str = Field(..., min_length=1, description="User prompt for the supervisor.")
    thread_id: str | None = Field(
        default=None,
        description="Optional existing LangGraph thread ID to continue.",
    )


class ResumeRequest(BaseModel):
    """Payload for resuming a paused human-in-the-loop run."""

    decision: dict[str, Any] = Field(
        ...,
        description="Approval decision payload passed to Command(resume=decision).",
    )


def _redact_secrets(text: str, settings: Settings, extra_secrets: tuple[str, ...] = ()) -> str:
    """Ensure API key / token values never appear in error messages or responses."""
    sanitized = text
    for secret in (
        settings.openrouter_api_key,
        settings.google_api_key,
        settings.anthropic_api_key,
        settings.openai_api_key,
        settings.telegram_bot_token,
        *extra_secrets,
    ):
        if secret and len(secret) >= 4:
            sanitized = sanitized.replace(secret, "[REDACTED]")
    return sanitized


def create_app(
    runner: AgentRunner | None = None,
    settings: Settings | None = None,
    runtime_config_store: RuntimeConfigStore | None = None,
    telegram_bot: TelegramBotService | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance.

    Accepts injected ``runner``, ``settings``, ``runtime_config_store``,
    and ``telegram_bot`` for deterministic testing.
    """
    resolved_settings = settings or get_settings()
    resolved_runtime_store = runtime_config_store or RuntimeConfigStore(
        resolved_settings.runtime_config_path
    )
    resolved_runner = runner or AgentRunner(settings=resolved_settings)
    resolved_telegram_bot = telegram_bot or TelegramBotService(
        runner=resolved_runner,
        config_provider=lambda: resolved_runtime_store.resolve(resolved_settings),
    )

    initial_effective = resolved_runtime_store.resolve(resolved_settings)
    scheduler_settings = resolved_settings.model_copy(
        update={
            "scheduler_enabled": initial_effective.scheduler_enabled,
            "timezone": initial_effective.timezone,
        }
    )
    scheduler = AgentScheduler(
        runner=resolved_runner,
        settings=scheduler_settings,
        on_run_complete=resolved_telegram_bot.notify_run,
        trigger_overrides=initial_effective.trigger_overrides,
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
        title="Personal Agent",
        description="Multi-model LangGraph personal assistant with HITL approvals.",
        version="0.1.0",
        lifespan=lifespan,
    )

    # Store dependencies on app.state for inspection/debugging.
    api.state.settings = resolved_settings
    api.state.runtime_config_store = resolved_runtime_store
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
            "agent_chat_ui_url": "https://agentchat.vercel.app/",
            "graphs": ["supervisor", "email_jobs", "email_job_watch", "jira"],
        }

    @api.post("/api/chat")
    async def chat(payload: ChatRequest) -> dict[str, Any]:
        message = payload.message.strip()
        if not message:
            raise HTTPException(status_code=400, detail="Message cannot be empty.")
        try:
            return await resolved_runner.start_run(
                message=message,
                thread_id=payload.thread_id,
                source="user",
            )
        except KeyError as exc:
            raise HTTPException(
                status_code=404,
                detail=_redact_secrets(str(exc), resolved_settings),
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail=_redact_secrets(str(exc), resolved_settings),
            ) from exc

    @api.get("/api/runs")
    async def list_runs() -> list[dict[str, Any]]:
        return await resolved_runner.list_runs()

    @api.get("/api/runs/{thread_id}")
    async def get_run(thread_id: str) -> dict[str, Any]:
        run = await resolved_runner.get_run(thread_id)
        if run is None:
            raise HTTPException(
                status_code=404,
                detail=f"Run not found for thread_id={thread_id!r}.",
            )
        return run

    @api.post("/api/runs/{thread_id}/resume")
    async def resume_run(thread_id: str, payload: ResumeRequest) -> dict[str, Any]:
        try:
            return await resolved_runner.resume_run(thread_id, payload.decision)
        except KeyError as exc:
            raise HTTPException(
                status_code=404,
                detail=_redact_secrets(str(exc), resolved_settings),
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail=_redact_secrets(str(exc), resolved_settings),
            ) from exc

    @api.post("/api/trigger/{task}")
    async def trigger_scheduled(task: str) -> dict[str, Any]:
        if task not in VALID_TASKS:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid task {task!r}. Expected one of: {', '.join(VALID_TASKS)}.",
            )
        typed_task: Literal["email_jobs", "email_job_watch", "jira_hours"]
        if task == "email_jobs":
            typed_task = "email_jobs"
        elif task == "email_job_watch":
            typed_task = "email_job_watch"
        else:
            typed_task = "jira_hours"
        try:
            return await resolved_runner.trigger_scheduled(typed_task)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail=_redact_secrets(str(exc), resolved_settings),
            ) from exc

    @api.post("/api/webhooks/{task}")
    async def trigger_webhook(
        task: str,
        request: Request,
        x_webhook_token: str | None = Header(default=None, alias="X-Webhook-Token"),
    ) -> dict[str, Any]:
        if task not in VALID_TASKS:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid task {task!r}. Expected one of: {', '.join(VALID_TASKS)}.",
            )
        eff = resolved_runtime_store.resolve(resolved_settings)
        if eff.webhook_secret:
            provided = (x_webhook_token or "").strip()
            if not provided or not hmac.compare_digest(provided, eff.webhook_secret):
                raise HTTPException(status_code=401, detail="Invalid or missing webhook token.")
        custom_prompt: str | None = None
        raw_body = await request.body()
        if raw_body:
            try:
                body_json = await request.json()
            except Exception as exc:
                raise HTTPException(
                    status_code=400, detail="Webhook body must be valid JSON."
                ) from exc
            if isinstance(body_json, dict) and isinstance(body_json.get("message"), str):
                custom_prompt = body_json["message"].strip() or None
        typed_task: Literal["email_jobs", "email_job_watch", "jira_hours"]
        if task == "email_jobs":
            typed_task = "email_jobs"
        elif task == "email_job_watch":
            typed_task = "email_job_watch"
        else:
            typed_task = "jira_hours"
        try:
            return await resolved_runner.trigger_scheduled(typed_task, prompt=custom_prompt)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail=_redact_secrets(str(exc), resolved_settings),
            ) from exc

    @api.get("/api/scheduler")
    async def get_scheduler_status() -> dict[str, Any]:
        return scheduler.status()

    return api


app = create_app()

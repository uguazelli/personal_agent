"""FastAPI backend exposing chat, HITL approvals, traces, scheduler, and mock state."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from personal_agent.config.models import load_model_configs
from personal_agent.config.settings import Settings, get_settings
from personal_agent.integrations.mock import MockStore
from personal_agent.runner import AgentRunner
from personal_agent.scheduler import AgentScheduler

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"
VALID_TASKS: tuple[Literal["email_jobs", "jira_hours"], ...] = (
    "email_jobs",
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


def _redact_secrets(text: str, settings: Settings) -> str:
    """Ensure API key values never appear in error messages or responses."""
    sanitized = text
    for secret in (
        settings.openrouter_api_key,
        settings.google_api_key,
        settings.anthropic_api_key,
        settings.openai_api_key,
    ):
        if secret and len(secret) >= 4:
            sanitized = sanitized.replace(secret, "[REDACTED]")
    return sanitized


def create_app(
    runner: AgentRunner | None = None,
    settings: Settings | None = None,
    mock_store: MockStore | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance.

    Accepts injected ``runner``, ``settings``, and ``mock_store`` for testing
    with stub LLMs and temporary SQLite/JSON storage.
    """
    resolved_settings = settings or get_settings()
    resolved_mock_store = (
        mock_store
        or getattr(runner, "mock_store", None)
        or MockStore(resolved_settings.mock_state_path)
    )
    resolved_runner = runner or AgentRunner(
        settings=resolved_settings,
        mock_store=resolved_mock_store,
    )
    scheduler = AgentScheduler(runner=resolved_runner, settings=resolved_settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await resolved_runner.startup()
        scheduler.start()
        try:
            yield
        finally:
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
    api.state.mock_store = resolved_mock_store
    api.state.runner = resolved_runner
    api.state.scheduler = scheduler

    @api.exception_handler(Exception)
    async def unhandled_exception_handler(
        _request: Request, exc: Exception
    ) -> JSONResponse:
        logger.exception("Unhandled API error: %s", _redact_secrets(str(exc), resolved_settings))
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error."},
        )

    @api.get("/", include_in_schema=False)
    async def serve_dashboard() -> FileResponse:
        index_path = STATIC_DIR / "index.html"
        if not index_path.is_file():
            raise HTTPException(status_code=404, detail="Dashboard UI not found.")
        return FileResponse(index_path, media_type="text/html")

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
        typed_task: Literal["email_jobs", "jira_hours"] = (
            "email_jobs" if task == "email_jobs" else "jira_hours"
        )
        try:
            return await resolved_runner.trigger_scheduled(typed_task)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail=_redact_secrets(str(exc), resolved_settings),
            ) from exc

    @api.get("/api/models")
    async def get_models() -> dict[str, Any]:
        try:
            configs = load_model_configs(resolved_settings.models_config_path)
        except FileNotFoundError as exc:
            raise HTTPException(
                status_code=404,
                detail=_redact_secrets(str(exc), resolved_settings),
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail=_redact_secrets(str(exc), resolved_settings),
            ) from exc

        return {
            "models": {role: cfg.model_dump() for role, cfg in configs.items()},
            "scheduler": scheduler.status(),
            "timezone": resolved_settings.timezone,
            "api_keys_configured": {
                "openrouter": bool(resolved_settings.openrouter_api_key),
                "google": bool(resolved_settings.google_api_key),
                "anthropic": bool(resolved_settings.anthropic_api_key),
                "openai": bool(resolved_settings.openai_api_key),
            },
        }

    @api.get("/api/scheduler")
    async def get_scheduler_status() -> dict[str, Any]:
        return scheduler.status()

    @api.get("/api/mock-state")
    async def get_mock_state() -> dict[str, Any]:
        return resolved_mock_store.load()

    @api.post("/api/mock-state/reset")
    async def reset_mock_state() -> dict[str, Any]:
        return resolved_mock_store.reset()

    return api


app = create_app()

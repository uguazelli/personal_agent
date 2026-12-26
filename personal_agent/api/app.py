"""FastAPI backend exposing chat, HITL approvals, traces, scheduler, and settings."""

from __future__ import annotations

import hmac
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from personal_agent.agents_registry import (
    AGENT_SPECS,
    AGENT_SPECS_BY_ID,
    DEFAULT_PROMPTS,
    describe_tools,
    resolve_prompt,
)
from personal_agent.config.models import (
    SUPPORTED_PROVIDERS,
    RoleModelConfig,
    load_model_configs,
)
from personal_agent.config.runtime import RuntimeConfigStore
from personal_agent.config.settings import Settings, get_settings
from personal_agent.runner import AgentRunner
from personal_agent.scheduler import JOB_SPECS, AgentScheduler, validate_cron_expression
from personal_agent.telegram_bot import TelegramBotService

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


class SettingsUpdateRequest(BaseModel):
    """Payload for updating write-only runtime settings via the dashboard UI."""

    telegram_enabled: bool | None = None
    telegram_bot_token: str | None = None
    clear_telegram_bot_token: bool = False
    telegram_allowed_user_ids: str | None = None
    scheduler_enabled: bool | None = None
    timezone: str | None = None
    openrouter_api_key: str | None = None
    clear_openrouter_api_key: bool = False
    openai_api_key: str | None = None
    clear_openai_api_key: bool = False
    google_api_key: str | None = None
    clear_google_api_key: bool = False
    anthropic_api_key: str | None = None
    clear_anthropic_api_key: bool = False
    ollama_base_url: str | None = None


class ModelsUpdateRequest(BaseModel):
    """Payload for saving per-role model routing overrides."""

    models: dict[str, dict[str, Any]] = Field(
        ...,
        description="Mapping of role name to {provider, model, temperature, max_tokens?}.",
    )


class AgentUpdateRequest(BaseModel):
    """Payload for updating a single agent's model routing and/or prompts."""

    models: dict[str, dict[str, Any]] | None = None
    prompts: dict[str, str] | None = None


class TriggersUpdateRequest(BaseModel):
    """Payload for updating scheduler triggers and optional webhook secret."""

    scheduler_enabled: bool | None = None
    timezone: str | None = None
    triggers: list[dict[str, Any]] | None = None
    webhook_secret: str | None = None
    clear_webhook_secret: bool = False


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

    @api.get("/", include_in_schema=False)
    async def serve_dashboard() -> FileResponse:
        index_path = STATIC_DIR / "index.html"
        if not index_path.is_file():
            raise HTTPException(status_code=404, detail="Dashboard UI not found.")
        return FileResponse(index_path, media_type="text/html")

    api.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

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
        eff = resolved_runtime_store.resolve(resolved_settings)
        try:
            configs = load_model_configs(
                resolved_settings.models_config_path,
                overrides=eff.model_overrides or None,
            )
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
            "overridden_roles": sorted(
                role for role in eff.model_overrides if role in configs
            ),
            "supported_providers": list(SUPPORTED_PROVIDERS),
            "scheduler": scheduler.status(),
            "timezone": eff.timezone,
            "api_keys_configured": {
                "openrouter": bool(eff.openrouter_api_key),
                "google": bool(eff.google_api_key),
                "anthropic": bool(eff.anthropic_api_key),
                "openai": bool(eff.openai_api_key),
            },
            "ollama_base_url": eff.ollama_base_url,
        }

    @api.put("/api/models")
    async def update_models(payload: ModelsUpdateRequest) -> dict[str, Any]:
        try:
            base_configs = load_model_configs(resolved_settings.models_config_path)
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        validated_overrides: dict[str, dict[str, Any]] = {}
        for role, raw_cfg in payload.models.items():
            if role not in base_configs:
                available = ", ".join(sorted(base_configs.keys()))
                raise HTTPException(
                    status_code=400,
                    detail=f"Unknown model role {role!r}. Available roles: {available}.",
                )
            try:
                parsed = RoleModelConfig.model_validate(raw_cfg)
            except Exception as exc:
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid config for role {role!r}: {exc}",
                ) from exc
            provider = parsed.provider.strip().lower()
            if provider not in SUPPORTED_PROVIDERS:
                supported = ", ".join(SUPPORTED_PROVIDERS)
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Unsupported provider {parsed.provider!r} for role {role!r}. "
                        f"Supported: {supported}."
                    ),
                )
            normalized = parsed.model_copy(
                update={"provider": provider, "model": parsed.model.strip()}
            )
            if normalized != base_configs[role]:
                validated_overrides[role] = normalized.model_dump()

        resolved_runtime_store.update({"model_overrides": validated_overrides})
        return await get_models()

    @api.post("/api/models/reset")
    async def reset_models() -> dict[str, Any]:
        resolved_runtime_store.reset_model_overrides()
        return await get_models()

    def _build_agents_payload() -> dict[str, Any]:
        eff = resolved_runtime_store.resolve(resolved_settings)
        base_configs = load_model_configs(resolved_settings.models_config_path)
        active_configs = load_model_configs(
            resolved_settings.models_config_path,
            overrides=eff.model_overrides or None,
        )
        email_client = getattr(resolved_runner, "email_client", None)
        jira_client = getattr(resolved_runner, "jira_client", None)
        agents_out: list[dict[str, Any]] = []
        for spec in AGENT_SPECS:
            roles_out = [
                {
                    "role": role,
                    **active_configs[role].model_dump(),
                    "default": base_configs[role].model_dump(),
                    "overridden": role in eff.model_overrides,
                }
                for role in spec.model_roles
                if role in active_configs
            ]
            prompts_out = [
                {
                    "key": key,
                    "content": resolve_prompt(key, eff.prompt_overrides),
                    "default": DEFAULT_PROMPTS[key],
                    "overridden": key in eff.prompt_overrides,
                }
                for key in spec.prompt_keys
            ]
            tools_out = (
                describe_tools(spec, email_client=email_client, jira_client=jira_client)
                if email_client is not None and jira_client is not None
                else []
            )
            agents_out.append(
                {
                    "id": spec.id,
                    "name": spec.name,
                    "description": spec.description,
                    "hitl_gated": spec.hitl_gated,
                    "model_roles": roles_out,
                    "prompts": prompts_out,
                    "tools": tools_out,
                }
            )
        return {
            "agents": agents_out,
            "supported_providers": list(SUPPORTED_PROVIDERS),
            "api_keys_configured": {
                "openrouter": bool(eff.openrouter_api_key),
                "google": bool(eff.google_api_key),
                "anthropic": bool(eff.anthropic_api_key),
                "openai": bool(eff.openai_api_key),
            },
        }

    def _build_triggers_payload() -> dict[str, Any]:
        eff = resolved_runtime_store.resolve(resolved_settings)
        sched_status = scheduler.status()
        webhooks = [
            {
                "id": f"webhook_{task}",
                "task": task,
                "method": "POST",
                "path": f"/api/webhooks/{task}",
                "secret_configured": bool(eff.webhook_secret),
            }
            for task in VALID_TASKS
        ]
        return {
            "scheduler": sched_status,
            "triggers": sched_status["jobs"],
            "webhooks": webhooks,
            "webhook_secret_configured": bool(eff.webhook_secret),
        }

    @api.get("/api/agents")
    async def list_agents() -> dict[str, Any]:
        return _build_agents_payload()

    @api.put("/api/agents/{agent_id}")
    async def update_agent(agent_id: str, payload: AgentUpdateRequest) -> dict[str, Any]:
        spec = AGENT_SPECS_BY_ID.get(agent_id)
        if spec is None:
            raise HTTPException(status_code=404, detail=f"Unknown agent {agent_id!r}.")

        eff = resolved_runtime_store.resolve(resolved_settings)
        base_configs = load_model_configs(resolved_settings.models_config_path)
        new_model_overrides = dict(eff.model_overrides)
        new_prompt_overrides = dict(eff.prompt_overrides)

        if payload.models:
            for role, raw_cfg in payload.models.items():
                if role not in spec.model_roles:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Role {role!r} does not belong to agent {agent_id!r}.",
                    )
                try:
                    parsed = RoleModelConfig.model_validate(raw_cfg)
                except Exception as exc:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Invalid config for role {role!r}: {exc}",
                    ) from exc
                provider = parsed.provider.strip().lower()
                if provider not in SUPPORTED_PROVIDERS:
                    supported = ", ".join(SUPPORTED_PROVIDERS)
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Unsupported provider {parsed.provider!r} for role {role!r}. "
                            f"Supported: {supported}."
                        ),
                    )
                normalized = parsed.model_copy(
                    update={"provider": provider, "model": parsed.model.strip()}
                )
                if normalized != base_configs[role]:
                    new_model_overrides[role] = normalized.model_dump()
                else:
                    new_model_overrides.pop(role, None)

        if payload.prompts:
            for key, raw_prompt in payload.prompts.items():
                if key not in spec.prompt_keys:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Prompt {key!r} does not belong to agent {agent_id!r}.",
                    )
                cleaned = raw_prompt.strip()
                if not cleaned or cleaned == DEFAULT_PROMPTS[key]:
                    new_prompt_overrides.pop(key, None)
                else:
                    new_prompt_overrides[key] = cleaned

        resolved_runtime_store.update(
            {
                "model_overrides": new_model_overrides,
                "prompt_overrides": new_prompt_overrides,
            }
        )
        return _build_agents_payload()

    @api.post("/api/agents/{agent_id}/reset")
    async def reset_agent(agent_id: str) -> dict[str, Any]:
        spec = AGENT_SPECS_BY_ID.get(agent_id)
        if spec is None:
            raise HTTPException(status_code=404, detail=f"Unknown agent {agent_id!r}.")
        eff = resolved_runtime_store.resolve(resolved_settings)
        new_model_overrides = {
            k: v for k, v in eff.model_overrides.items() if k not in spec.model_roles
        }
        new_prompt_overrides = {
            k: v for k, v in eff.prompt_overrides.items() if k not in spec.prompt_keys
        }
        resolved_runtime_store.update(
            {
                "model_overrides": new_model_overrides,
                "prompt_overrides": new_prompt_overrides,
            }
        )
        return _build_agents_payload()

    @api.get("/api/triggers")
    async def get_triggers() -> dict[str, Any]:
        return _build_triggers_payload()

    @api.put("/api/triggers")
    async def update_triggers(payload: TriggersUpdateRequest) -> dict[str, Any]:
        eff = resolved_runtime_store.resolve(resolved_settings)
        valid_job_ids = {spec["id"]: spec for spec in JOB_SPECS}
        new_overrides = dict(eff.trigger_overrides)

        if payload.triggers is not None:
            for item in payload.triggers:
                job_id = str(item.get("id") or "").strip()
                if job_id not in valid_job_ids:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Unknown trigger id {job_id!r}.",
                    )
                default_spec = valid_job_ids[job_id]
                raw_cron = str(item.get("cron") or default_spec["cron"])
                try:
                    cron = validate_cron_expression(raw_cron)
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
                enabled = bool(item.get("enabled", default_spec["enabled"]))
                raw_prompt = item.get("prompt")
                prompt = (
                    raw_prompt.strip()
                    if isinstance(raw_prompt, str) and raw_prompt.strip()
                    else default_spec["prompt"]
                )
                if (
                    enabled == default_spec["enabled"]
                    and cron == default_spec["cron"]
                    and prompt == default_spec["prompt"]
                ):
                    new_overrides.pop(job_id, None)
                else:
                    entry: dict[str, Any] = {"enabled": enabled, "cron": cron}
                    if prompt != default_spec["prompt"]:
                        entry["prompt"] = prompt
                    new_overrides[job_id] = entry

        patch: dict[str, Any] = {"trigger_overrides": new_overrides}
        if payload.scheduler_enabled is not None:
            patch["scheduler_enabled"] = payload.scheduler_enabled
        if payload.timezone is not None and payload.timezone.strip():
            patch["timezone"] = payload.timezone.strip()
        if payload.clear_webhook_secret:
            patch["clear_webhook_secret"] = True
        elif payload.webhook_secret and payload.webhook_secret.strip():
            patch["webhook_secret"] = payload.webhook_secret.strip()

        resolved_runtime_store.update(patch)
        updated = resolved_runtime_store.resolve(resolved_settings)
        scheduler.reconfigure(
            enabled=updated.scheduler_enabled,
            timezone=updated.timezone,
            trigger_overrides=updated.trigger_overrides,
        )
        return _build_triggers_payload()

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
        typed_task: Literal["email_jobs", "jira_hours"] = (
            "email_jobs" if task == "email_jobs" else "jira_hours"
        )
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

    @api.get("/api/settings")
    async def get_runtime_settings() -> dict[str, Any]:
        return {
            **resolved_runtime_store.public_view(resolved_settings),
            "telegram_status": resolved_telegram_bot.status(),
            "scheduler": scheduler.status(),
        }

    @api.put("/api/settings")
    async def update_runtime_settings(payload: SettingsUpdateRequest) -> dict[str, Any]:
        previous = resolved_runtime_store.resolve(resolved_settings)
        try:
            resolved_runtime_store.update(payload.model_dump(exclude_unset=True))
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail=_redact_secrets(
                    str(exc),
                    resolved_settings,
                    extra_secrets=(
                        previous.telegram_bot_token,
                        payload.telegram_bot_token or "",
                    ),
                ),
            ) from exc

        effective = resolved_runtime_store.resolve(resolved_settings)
        if (
            effective.scheduler_enabled != previous.scheduler_enabled
            or effective.timezone != previous.timezone
        ):
            scheduler.reconfigure(
                enabled=effective.scheduler_enabled,
                timezone=effective.timezone,
                trigger_overrides=effective.trigger_overrides,
            )

        await resolved_telegram_bot.restart()
        return {
            **resolved_runtime_store.public_view(resolved_settings),
            "telegram_status": resolved_telegram_bot.status(),
            "scheduler": scheduler.status(),
        }

    return api


app = create_app()

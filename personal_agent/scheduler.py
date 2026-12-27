"""APScheduler integration for recurring Personal Agent tasks.

Schedules weekday runs against :meth:`AgentRunner.trigger_scheduled`:
- ``email_jobs_morning``: Mon-Fri at 09:00 -> ``email_jobs``
- ``jira_hours_eod``: Mon-Fri at 17:30 -> ``jira_hours``
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from personal_agent.config.settings import Settings, get_settings

logger = logging.getLogger(__name__)

ScheduledTask = Literal["email_jobs", "email_job_watch", "jira_hours"]

JOB_SPECS: tuple[dict[str, Any], ...] = (
    {
        "id": "email_jobs_morning",
        "name": "Morning Email & Job Check",
        "task": "email_jobs",
        "cron": "0 9 * * mon-fri",
        "schedule": "Mon-Fri 09:00",
        "prompt": "Scheduled run: triage unread emails and review matching jobs.",
        "enabled": True,
    },
    {
        "id": "email_job_watch_3x",
        "name": "Job Opportunity Email Watch (3x/day)",
        "task": "email_job_watch",
        "cron": "0 7,11,16 * * *",
        "schedule": "Daily 07:00, 11:00, 16:00",
        "prompt": "Scheduled run: check unread emails for new job opportunities.",
        "enabled": True,
    },
    {
        "id": "jira_hours_eod",
        "name": "End-of-Day Jira Hours",
        "task": "jira_hours",
        "cron": "30 17 * * mon-fri",
        "schedule": "Mon-Fri 17:30",
        "prompt": "Scheduled run: propose daily Jira worklogs.",
        "enabled": True,
    },
)


def validate_cron_expression(cron_expr: str) -> str:
    """Validate a 5-field crontab expression and return the normalized string."""
    normalized = " ".join(cron_expr.strip().split())
    if not normalized:
        raise ValueError("Cron expression cannot be empty.")
    try:
        CronTrigger.from_crontab(normalized)
    except Exception as exc:
        raise ValueError(
            f"Invalid cron expression {cron_expr!r}. "
            "Expected 5 fields like '0 9 * * mon-fri'."
        ) from exc
    return normalized


class AgentScheduler:
    """Manages weekday cron jobs for the Personal Agent runner."""

    def __init__(
        self,
        runner: Any,
        settings: Settings | None = None,
        on_run_complete: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        trigger_overrides: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self.runner = runner
        self.settings = settings or get_settings()
        self._tz = _resolve_timezone(self.settings.timezone)
        self._scheduler: AsyncIOScheduler | None = None
        self._on_run_complete = on_run_complete
        self._trigger_overrides: dict[str, dict[str, Any]] = dict(trigger_overrides or {})

    def _effective_job_spec(self, spec: dict[str, Any]) -> dict[str, Any]:
        override = self._trigger_overrides.get(spec["id"], {})
        enabled = bool(override["enabled"]) if "enabled" in override else bool(spec["enabled"])
        raw_cron = str(override.get("cron") or spec["cron"]).strip()
        try:
            cron = validate_cron_expression(raw_cron)
        except ValueError:
            logger.warning("Invalid cron override %r for %s; using default", raw_cron, spec["id"])
            cron = spec["cron"]
        raw_prompt = str(override.get("prompt") or "").strip()
        prompt = raw_prompt or spec["prompt"]
        return {
            **spec,
            "enabled": enabled,
            "cron": cron,
            "prompt": prompt,
            "schedule": cron if cron != spec["cron"] else spec["schedule"],
        }

    def reconfigure(
        self,
        *,
        enabled: bool,
        timezone: str,
        trigger_overrides: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        """Apply updated scheduler settings and restart cleanly in place."""
        self.stop()
        self.settings = self.settings.model_copy(
            update={"scheduler_enabled": enabled, "timezone": timezone}
        )
        if trigger_overrides is not None:
            self._trigger_overrides = dict(trigger_overrides)
        self._tz = _resolve_timezone(self.settings.timezone)
        self.start()

    async def _run_job(self, job_id: str, task: ScheduledTask) -> None:
        """Execute a scheduled task while isolating failures from the scheduler loop."""
        logger.info("Running scheduled job %s (task=%s)", job_id, task)
        raw_spec = next((s for s in JOB_SPECS if s["id"] == job_id), None)
        prompt = self._effective_job_spec(raw_spec)["prompt"] if raw_spec else None
        try:
            run = await self.runner.trigger_scheduled(task, prompt=prompt)
            if self._on_run_complete is not None and isinstance(run, dict):
                if task == "email_job_watch" and not run.get("should_notify"):
                    logger.info(
                        "Scheduled job %s found no new job opportunities; skipping notification",
                        job_id,
                    )
                    return
                await self._on_run_complete(run)
        except Exception:
            logger.exception("Scheduled job %s (task=%s) failed", job_id, task)

    def start(self) -> None:
        """Start the APScheduler instance if ``settings.scheduler_enabled`` is true."""
        if not self.settings.scheduler_enabled:
            logger.info("Scheduler disabled (SCHEDULER_ENABLED=false); skipping start")
            return

        if self._scheduler is not None and self._scheduler.running:
            logger.debug("Scheduler already running")
            return

        scheduler = AsyncIOScheduler(timezone=self._tz)
        scheduled_count = 0
        for raw_spec in JOB_SPECS:
            spec = self._effective_job_spec(raw_spec)
            if not spec["enabled"]:
                continue
            trigger = CronTrigger.from_crontab(spec["cron"], timezone=self._tz)
            scheduler.add_job(
                self._run_job,
                trigger=trigger,
                args=[spec["id"], spec["task"]],
                id=spec["id"],
                name=spec["name"],
                replace_existing=True,
                coalesce=True,
                misfire_grace_time=300,
            )
            scheduled_count += 1

        scheduler.start()
        self._scheduler = scheduler
        logger.info(
            "Scheduler started with %d active job(s) (timezone=%s)",
            scheduled_count,
            self._tz.key,
        )

    def stop(self) -> None:
        """Gracefully shut down the scheduler if it is currently running."""
        if self._scheduler is None:
            return
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)
            logger.info("Scheduler stopped")
        self._scheduler = None

    def status(self) -> dict[str, Any]:
        """Return a JSON-serializable summary of scheduler state and configured jobs."""
        running = bool(self._scheduler is not None and self._scheduler.running)
        live_jobs: dict[str, Any] = {}
        if self._scheduler is not None and running:
            for job in self._scheduler.get_jobs():
                live_jobs[job.id] = job

        jobs_out: list[dict[str, Any]] = []
        for raw_spec in JOB_SPECS:
            spec = self._effective_job_spec(raw_spec)
            live = live_jobs.get(spec["id"])
            next_run = (
                live.next_run_time.isoformat()
                if live is not None and live.next_run_time is not None
                else None
            )
            jobs_out.append(
                {
                    "id": spec["id"],
                    "name": spec["name"],
                    "task": spec["task"],
                    "type": "schedule",
                    "enabled": spec["enabled"],
                    "cron": spec["cron"],
                    "default_cron": raw_spec["cron"],
                    "prompt": spec["prompt"],
                    "default_prompt": raw_spec["prompt"],
                    "schedule": spec["schedule"],
                    "next_run_time": next_run,
                }
            )

        return {
            "enabled": bool(self.settings.scheduler_enabled),
            "running": running,
            "timezone": self.settings.timezone,
            "jobs": jobs_out,
        }


def _resolve_timezone(tz_name: str) -> ZoneInfo:
    """Resolve an IANA timezone name, falling back to UTC on invalid values."""
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        logger.warning("Unknown timezone %r; falling back to UTC", tz_name)
        return ZoneInfo("UTC")

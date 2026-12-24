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

ScheduledTask = Literal["email_jobs", "jira_hours"]

JOB_SPECS: tuple[dict[str, Any], ...] = (
    {
        "id": "email_jobs_morning",
        "name": "Morning Email & Job Check",
        "task": "email_jobs",
        "day_of_week": "mon-fri",
        "hour": 9,
        "minute": 0,
        "schedule": "Mon-Fri 09:00",
    },
    {
        "id": "jira_hours_eod",
        "name": "End-of-Day Jira Hours",
        "task": "jira_hours",
        "day_of_week": "mon-fri",
        "hour": 17,
        "minute": 30,
        "schedule": "Mon-Fri 17:30",
    },
)


class AgentScheduler:
    """Manages weekday cron jobs for the Personal Agent runner."""

    def __init__(
        self,
        runner: Any,
        settings: Settings | None = None,
        on_run_complete: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> None:
        self.runner = runner
        self.settings = settings or get_settings()
        self._tz = _resolve_timezone(self.settings.timezone)
        self._scheduler: AsyncIOScheduler | None = None
        self._on_run_complete = on_run_complete

    def reconfigure(self, *, enabled: bool, timezone: str) -> None:
        """Apply updated scheduler settings and restart cleanly in place."""
        self.stop()
        self.settings = self.settings.model_copy(
            update={"scheduler_enabled": enabled, "timezone": timezone}
        )
        self._tz = _resolve_timezone(self.settings.timezone)
        self.start()

    async def _run_job(self, job_id: str, task: ScheduledTask) -> None:
        """Execute a scheduled task while isolating failures from the scheduler loop."""
        logger.info("Running scheduled job %s (task=%s)", job_id, task)
        try:
            run = await self.runner.trigger_scheduled(task)
            if self._on_run_complete is not None and isinstance(run, dict):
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
        for spec in JOB_SPECS:
            trigger = CronTrigger(
                day_of_week=spec["day_of_week"],
                hour=spec["hour"],
                minute=spec["minute"],
                timezone=self._tz,
            )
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

        scheduler.start()
        self._scheduler = scheduler
        logger.info(
            "Scheduler started with %d weekday jobs (timezone=%s)",
            len(JOB_SPECS),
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
        for spec in JOB_SPECS:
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

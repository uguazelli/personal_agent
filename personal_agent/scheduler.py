"""APScheduler integration for the recurring Email Job Opportunity Watcher.

Schedules daily runs against the compiled `email_job_watch` graph:
- ``email_job_watch_3x``: Daily at 07:00, 11:00, and 16:00
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from personal_agent.config.settings import Settings, get_settings

logger = logging.getLogger(__name__)

JOB_ID = "email_job_watch_3x"
JOB_NAME = "Job Opportunity Email Watch (3x/day)"
JOB_CRON = "0 7,11,16 * * *"
JOB_SCHEDULE = "Daily 07:00, 11:00, 16:00"


class AgentScheduler:
    """Manages the 3x/day cron job for the `email_job_watch` graph."""

    def __init__(
        self,
        graph: Any,
        settings: Settings | None = None,
        on_run_complete: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> None:
        self.graph = graph
        self.settings = settings or get_settings()
        self._tz = _resolve_timezone(self.settings.timezone)
        self._scheduler: AsyncIOScheduler | None = None
        self._on_run_complete = on_run_complete

    async def _run_job(self) -> None:
        """Execute a scheduled watch while isolating failures and skipping empty alerts."""
        logger.info("Running scheduled job %s", JOB_ID)
        try:
            run = await self.graph.ainvoke({})
            if self._on_run_complete is not None and isinstance(run, dict):
                if not run.get("should_notify"):
                    logger.info(
                        "Scheduled job %s found no new opportunities; skipping alert",
                        JOB_ID,
                    )
                    return
                await self._on_run_complete(run)
        except Exception:
            logger.exception("Scheduled job %s failed", JOB_ID)

    def start(self) -> None:
        """Start the APScheduler instance if ``settings.scheduler_enabled`` is true."""
        if not self.settings.scheduler_enabled:
            logger.info("Scheduler disabled (SCHEDULER_ENABLED=false); skipping start")
            return

        if self._scheduler is not None and self._scheduler.running:
            return

        scheduler = AsyncIOScheduler(timezone=self._tz)
        scheduler.add_job(
            self._run_job,
            trigger=CronTrigger.from_crontab(JOB_CRON, timezone=self._tz),
            id=JOB_ID,
            name=JOB_NAME,
            replace_existing=True,
            coalesce=True,
            misfire_grace_time=300,
        )
        scheduler.start()
        self._scheduler = scheduler
        logger.info("Scheduler started (timezone=%s)", self._tz.key)

    def stop(self) -> None:
        """Gracefully shut down the scheduler if it is currently running."""
        if self._scheduler is None:
            return
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)
            logger.info("Scheduler stopped")
        self._scheduler = None

    def status(self) -> dict[str, Any]:
        """Return a JSON-serializable summary of scheduler state and the watch job."""
        running = bool(self._scheduler is not None and self._scheduler.running)
        live = (
            self._scheduler.get_job(JOB_ID)
            if (self._scheduler is not None and running)
            else None
        )
        next_run = (
            live.next_run_time.isoformat()
            if live is not None and live.next_run_time is not None
            else None
        )
        return {
            "enabled": bool(self.settings.scheduler_enabled),
            "running": running,
            "timezone": self.settings.timezone,
            "jobs": [
                {
                    "id": JOB_ID,
                    "name": JOB_NAME,
                    "cron": JOB_CRON,
                    "schedule": JOB_SCHEDULE,
                    "next_run_time": next_run,
                }
            ],
        }


def _resolve_timezone(tz_name: str) -> ZoneInfo:
    """Resolve an IANA timezone name, falling back to UTC on invalid values."""
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        logger.warning("Unknown timezone %r; falling back to UTC", tz_name)
        return ZoneInfo("UTC")

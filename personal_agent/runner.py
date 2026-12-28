"""Minimal async runtime running `email_job_watch` with SQLite deduplication.

LangGraph concepts taught in this module:
- **Direct Graph Invocation**: Because `email_job_watch` has no `interrupt()`,
  `ainvoke()` runs straight to completion and returns the final state dict.
- **External Deduplication**: Persists seen `email_id` values in SQLite
  (`notified_emails`) so scheduled checks skip already-inspected messages and
  avoid redundant LLM calls.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import aiosqlite
from langchain_core.language_models.chat_models import BaseChatModel

from personal_agent.config.settings import Settings, get_settings
from personal_agent.graphs.email_job_watch import build_email_job_watch_graph
from personal_agent.integrations.base import EmailClient
from personal_agent.integrations.imap_email import build_default_email_client
from personal_agent.state import utc_now_iso

_NOTIFIED_EMAILS_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS notified_emails (
    email_id TEXT PRIMARY KEY,
    seen_at TEXT NOT NULL
)
"""


class AgentRunner:
    """Lifecycle wrapper around `email_job_watch` and SQLite deduplication."""

    def __init__(
        self,
        settings: Settings | None = None,
        email_client: EmailClient | None = None,
        llm_factory: Callable[[str], BaseChatModel] | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.email_client: EmailClient = email_client or build_default_email_client(self.settings)
        self._llm_factory = llm_factory
        self._db: aiosqlite.Connection | None = None
        self._graph: Any | None = None
        self._seen_email_ids: set[str] = set()
        self._pending_seen_ids: list[str] = []

    async def startup(self) -> None:
        """Open SQLite `notified_emails` table and compile `email_job_watch`."""
        if self._graph is not None:
            return

        db_path = Path(self.settings.sqlite_db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)

        db = await aiosqlite.connect(str(db_path))
        try:
            await db.execute("PRAGMA busy_timeout = 5000")
            await db.execute(_NOTIFIED_EMAILS_SCHEMA_SQL)
            await db.commit()
            async with db.execute("SELECT email_id FROM notified_emails") as cursor:
                self._seen_email_ids = {str(row[0]) for row in await cursor.fetchall()}
        except Exception:
            await db.close()
            raise

        self._db = db
        self._graph = build_email_job_watch_graph(
            email_client=self.email_client,
            llm_factory=self._llm_factory,
            settings=self.settings,
            is_seen=self._is_email_seen,
            mark_seen=self._mark_emails_seen,
        )

    async def shutdown(self) -> None:
        """Close the SQLite connection cleanly."""
        db = self._db
        self._db = None
        self._graph = None
        if db is not None:
            await db.close()

    def _is_email_seen(self, email_id: str) -> bool:
        return email_id in self._seen_email_ids

    def _mark_emails_seen(self, email_ids: list[str]) -> None:
        for email_id in email_ids:
            if email_id and email_id not in self._seen_email_ids:
                self._seen_email_ids.add(email_id)
                self._pending_seen_ids.append(email_id)

    async def _flush_seen_emails(self) -> None:
        if not self._pending_seen_ids or self._db is None:
            return
        now = utc_now_iso()
        batch = [(eid, now) for eid in self._pending_seen_ids]
        self._pending_seen_ids.clear()
        await self._db.executemany(
            "INSERT OR IGNORE INTO notified_emails (email_id, seen_at) VALUES (?, ?)",
            batch,
        )
        await self._db.commit()

    async def run_watch(self, *, source: str = "user") -> dict[str, Any]:
        """Run `email_job_watch` once, persist seen email IDs, and return results."""
        if self._graph is None or self._db is None:
            raise RuntimeError(
                "AgentRunner is not started. Call `await runner.startup()` first."
            )
        result = await self._graph.ainvoke({"source": source})
        await self._flush_seen_emails()
        return {
            "source": source,
            "should_notify": bool(result.get("should_notify", False)),
            "opportunities": list(result.get("opportunities") or []),
            "assistant_message": str(result.get("assistant_message") or ""),
            "trace": list(result.get("trace") or []),
        }

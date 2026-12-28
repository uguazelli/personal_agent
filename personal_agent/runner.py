"""Async runtime orchestrating the Email Job Watch graph and SQLite persistence.

LangGraph concepts taught in this module:
- **Checkpointing (`AsyncSqliteSaver`)**: Stores graph snapshots keyed by
  `configurable.thread_id` so run history survives process restarts.
- **State Snapshots (`aget_state`)**: Lets the backend inspect final values and
  execution traces without mutating graph state.
- **External Deduplication**: Tracks seen `email_id` values in SQLite
  (`notified_emails`) so scheduled checks skip already-inspected messages and
  avoid redundant LLM calls.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import aiosqlite
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from personal_agent.config.models import get_llm
from personal_agent.config.runtime import RuntimeConfigStore
from personal_agent.config.settings import Settings, get_settings
from personal_agent.graphs.email_job_watch import build_email_job_watch_graph
from personal_agent.integrations.base import EmailClient
from personal_agent.integrations.imap_email import build_default_email_client
from personal_agent.state import utc_now_iso

ScheduledTask = Literal["email_job_watch"]

DEFAULT_WATCH_PROMPT = "Scheduled run: check unread emails for new job opportunities."

_META_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS runs_meta (
    thread_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    intent TEXT,
    status TEXT NOT NULL,
    assistant_message TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
)
"""

_NOTIFIED_EMAILS_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS notified_emails (
    email_id TEXT PRIMARY KEY,
    seen_at TEXT NOT NULL
)
"""


class AgentRunner:
    """Lifecycle wrapper around the `email_job_watch` graph and SQLite checkpointer."""

    def __init__(
        self,
        settings: Settings | None = None,
        email_client: EmailClient | None = None,
        llm_factory: Callable[[str], BaseChatModel] | None = None,
        runtime_config_store: RuntimeConfigStore | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.email_client: EmailClient = email_client or build_default_email_client(self.settings)
        self.runtime_config_store = runtime_config_store or RuntimeConfigStore(
            self.settings.runtime_config_path
        )
        self._llm_factory = llm_factory
        self._exit_stack: AsyncExitStack | None = None
        self._checkpointer: AsyncSqliteSaver | None = None
        self._meta_conn: aiosqlite.Connection | None = None
        self._graph: Any | None = None
        self._seen_email_ids: set[str] = set()
        self._pending_seen_ids: list[str] = []

    async def startup(self) -> None:
        """Open SQLite checkpointer & metadata tables and compile `email_job_watch`."""
        if self._graph is not None:
            return

        db_path = Path(self.settings.sqlite_db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)

        exit_stack = AsyncExitStack()
        try:
            checkpointer = await exit_stack.enter_async_context(
                AsyncSqliteSaver.from_conn_string(str(db_path))
            )
            meta_conn = await exit_stack.enter_async_context(
                aiosqlite.connect(str(db_path))
            )
            meta_conn.row_factory = aiosqlite.Row
            await meta_conn.execute("PRAGMA busy_timeout = 5000")
            await meta_conn.execute(_META_SCHEMA_SQL)
            await meta_conn.execute(_NOTIFIED_EMAILS_SCHEMA_SQL)
            await meta_conn.commit()
            async with meta_conn.execute("SELECT email_id FROM notified_emails") as cursor:
                self._seen_email_ids = {str(row[0]) for row in await cursor.fetchall()}
        except Exception:
            await exit_stack.aclose()
            raise

        def _dynamic_llm(role: str) -> BaseChatModel:
            eff_settings = self.runtime_config_store.effective_settings(self.settings)
            eff_cfg = self.runtime_config_store.resolve(self.settings)
            return get_llm(
                role,
                settings=eff_settings,
                overrides=eff_cfg.model_overrides or None,
            )

        llm_factory = self._llm_factory or _dynamic_llm
        self._graph = build_email_job_watch_graph(
            email_client=self.email_client,
            checkpointer=checkpointer,
            llm_factory=llm_factory,
            settings=self.settings,
            is_seen=self._is_email_seen,
            mark_seen=self._mark_emails_seen,
            model_overrides_provider=lambda: self.runtime_config_store.resolve(
                self.settings
            ).model_overrides,
            prompt_overrides_provider=lambda: self.runtime_config_store.resolve(
                self.settings
            ).prompt_overrides,
        )
        self._exit_stack = exit_stack
        self._checkpointer = checkpointer
        self._meta_conn = meta_conn

    async def shutdown(self) -> None:
        """Close SQLite resources cleanly."""
        exit_stack = self._exit_stack
        self._exit_stack = None
        self._checkpointer = None
        self._meta_conn = None
        self._graph = None
        if exit_stack is not None:
            await exit_stack.aclose()

    def _is_email_seen(self, email_id: str) -> bool:
        return email_id in self._seen_email_ids

    def _mark_emails_seen(self, email_ids: list[str]) -> None:
        for email_id in email_ids:
            if email_id and email_id not in self._seen_email_ids:
                self._seen_email_ids.add(email_id)
                self._pending_seen_ids.append(email_id)

    async def _flush_seen_emails(self) -> None:
        if not self._pending_seen_ids or self._meta_conn is None:
            return
        now = utc_now_iso()
        batch = [(eid, now) for eid in self._pending_seen_ids]
        self._pending_seen_ids.clear()
        await self._meta_conn.executemany(
            "INSERT OR IGNORE INTO notified_emails (email_id, seen_at) VALUES (?, ?)",
            batch,
        )
        await self._meta_conn.commit()

    def _ensure_started(self) -> None:
        if self._graph is None or self._meta_conn is None:
            raise RuntimeError(
                "AgentRunner is not started. Call `await runner.startup()` first."
            )

    async def _upsert_meta(
        self,
        *,
        thread_id: str,
        source: str,
        intent: str,
        status: str,
        assistant_message: str,
        updated_at: str,
    ) -> None:
        assert self._meta_conn is not None
        await self._meta_conn.execute(
            """
            INSERT INTO runs_meta (thread_id, source, intent, status, assistant_message, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(thread_id) DO UPDATE SET
                source = excluded.source,
                intent = excluded.intent,
                status = excluded.status,
                assistant_message = excluded.assistant_message,
                updated_at = excluded.updated_at
            """,
            (thread_id, source, intent, status, assistant_message, updated_at),
        )
        await self._meta_conn.commit()

    async def _fetch_meta(self, thread_id: str) -> dict[str, Any] | None:
        assert self._meta_conn is not None
        async with self._meta_conn.execute(
            "SELECT thread_id, source, intent, status, assistant_message, updated_at "
            "FROM runs_meta WHERE thread_id = ?",
            (thread_id,),
        ) as cursor:
            row = await cursor.fetchone()
        return dict(row) if row is not None else None

    def _build_response(
        self,
        thread_id: str,
        snapshot: Any,
        meta: dict[str, Any] | None = None,
        *,
        updated_at: str | None = None,
    ) -> dict[str, Any]:
        values = getattr(snapshot, "values", None) or {}
        assistant_message = str(values.get("assistant_message") or "")
        if not assistant_message and meta:
            assistant_message = str(meta.get("assistant_message") or "")

        return {
            "thread_id": thread_id,
            "status": "completed",
            "source": str(values.get("source") or (meta or {}).get("source") or "user"),
            "intent": "email_job_watch",
            "assistant_message": assistant_message,
            "trace": list(values.get("trace") or []),
            "should_notify": bool(values.get("should_notify", False)),
            "opportunities": list(values.get("opportunities") or []),
            "updated_at": updated_at or (meta or {}).get("updated_at") or utc_now_iso(),
        }

    async def run_watch(
        self,
        *,
        source: str = "user",
        thread_id: str | None = None,
        prompt: str | None = None,
    ) -> dict[str, Any]:
        """Run the `email_job_watch` graph once and persist trace + seen emails."""
        self._ensure_started()
        resolved_thread_id = thread_id or uuid4().hex[:12]
        config = {"configurable": {"thread_id": resolved_thread_id}}
        effective_prompt = (prompt or "").strip() or DEFAULT_WATCH_PROMPT

        initial_state: dict[str, Any] = {
            "messages": [HumanMessage(content=effective_prompt)],
            "source": source,
            "assistant_message": "",
        }
        await self._graph.ainvoke(initial_state, config=config)
        await self._flush_seen_emails()
        snapshot = await self._graph.aget_state(config)
        now = utc_now_iso()
        response = self._build_response(resolved_thread_id, snapshot, updated_at=now)
        await self._upsert_meta(
            thread_id=resolved_thread_id,
            source=response["source"],
            intent=response["intent"],
            status=response["status"],
            assistant_message=response["assistant_message"],
            updated_at=now,
        )
        return response

    async def trigger_scheduled(
        self,
        task: ScheduledTask = "email_job_watch",
        *,
        prompt: str | None = None,
    ) -> dict[str, Any]:
        """Launch a scheduled `email_job_watch` run."""
        if task != "email_job_watch":
            raise ValueError(
                f"Unsupported scheduled task '{task}'. Expected 'email_job_watch'."
            )
        return await self.run_watch(source="scheduler", prompt=prompt)

    async def list_runs(self) -> list[dict[str, Any]]:
        """List recorded runs ordered by most recently updated first."""
        self._ensure_started()
        assert self._meta_conn is not None
        async with self._meta_conn.execute(
            "SELECT thread_id, source, intent, status, assistant_message, updated_at "
            "FROM runs_meta ORDER BY updated_at DESC"
        ) as cursor:
            rows = [dict(row) for row in await cursor.fetchall()]

        runs: list[dict[str, Any]] = []
        for meta in rows:
            thread_id = meta["thread_id"]
            config = {"configurable": {"thread_id": thread_id}}
            snapshot = await self._graph.aget_state(config)
            runs.append(self._build_response(thread_id, snapshot, meta=meta))
        return runs

    async def get_run(self, thread_id: str) -> dict[str, Any] | None:
        """Fetch a single run's full state and trace (or None)."""
        self._ensure_started()
        meta = await self._fetch_meta(thread_id)
        config = {"configurable": {"thread_id": thread_id}}
        snapshot = await self._graph.aget_state(config)
        values = getattr(snapshot, "values", None) or {}
        if meta is None and not values:
            return None
        return self._build_response(thread_id, snapshot, meta=meta)

"""Pure LangGraph state schemas and trace reducers.

LangGraph concepts taught in this module:
- **State**: A typed dictionary (`TypedDict`) representing the evolving memory of
  a graph execution. Every node reads fields from the state and returns a
  partial dict of updates.
- **Reducers**: Functions attached via `typing.Annotated[T, reducer]` that tell
  LangGraph *how* to merge a node's returned update into the existing state
  instead of blindly overwriting it.
  - `add_messages` appends new chat messages and deduplicates by message ID.
  - `append_trace` appends execution trace dicts while deduplicating exact
    duplicates so native subgraph composition never double-logs shared entries.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict, total=False):
    """Top-level state schema for the supervisor graph."""

    messages: Annotated[list[AnyMessage], add_messages]
    trace: Annotated[list[dict[str, Any]], append_trace]
    source: str
    forced_intent: str | None
    intent: str | None
    should_notify: bool
    opportunities: list[dict[str, Any]]
    assistant_message: str


class EmailJobsState(TypedDict, total=False):
    """State schema for the Email Triage & Job Applications subgraph."""

    messages: Annotated[list[AnyMessage], add_messages]
    trace: Annotated[list[dict[str, Any]], append_trace]
    source: str
    emails: list[dict[str, Any]]
    jobs: list[dict[str, Any]]
    triage_results: list[dict[str, Any]]
    job_scores: list[dict[str, Any]]
    draft_items: list[dict[str, Any]]
    approval_decision: dict[str, Any] | None
    executed_actions: list[dict[str, Any]]
    assistant_message: str


class EmailJobWatchState(TypedDict, total=False):
    """State schema for the scheduled Email Job Opportunity Watcher subgraph."""

    messages: Annotated[list[AnyMessage], add_messages]
    trace: Annotated[list[dict[str, Any]], append_trace]
    source: str
    emails: list[dict[str, Any]]
    unseen_emails: list[dict[str, Any]]
    opportunities: list[dict[str, Any]]
    should_notify: bool
    assistant_message: str


class JiraState(TypedDict, total=False):
    """State schema for the Jira Daily Worklog subgraph."""

    messages: Annotated[list[AnyMessage], add_messages]
    trace: Annotated[list[dict[str, Any]], append_trace]
    source: str
    target_date: str
    daily_target_hours: float
    existing_hours: float
    remaining_hours: float
    issues: list[dict[str, Any]]
    existing_worklogs: list[dict[str, Any]]
    proposed_entries: list[dict[str, Any]]
    validation_warnings: list[str]
    validation_errors: list[str]
    approval_decision: dict[str, Any] | None
    submitted_entries: list[dict[str, Any]]
    assistant_message: str


def utc_now_iso() -> str:
    """Return the current UTC timestamp as an ISO-8601 string."""
    return datetime.now(UTC).isoformat()


def dump_item(item: Any) -> dict[str, Any]:
    """Serialize a Pydantic model or plain dict into a JSON-safe dict."""
    if hasattr(item, "model_dump"):
        return item.model_dump()
    return dict(item)


def make_trace_entry(
    node: str,
    summary: str,
    model: str | None = None,
) -> dict[str, Any]:
    """Create a standardized execution trace entry matching the shared contract."""
    return {
        "node": node,
        "model": model,
        "summary": summary,
        "timestamp": utc_now_iso(),
    }


def append_trace(
    existing: list[dict[str, Any]] | None,
    new: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Append-only reducer for execution trace entries.

    When a compiled subgraph shares the `trace` key with its parent supervisor
    graph, LangGraph passes the parent's trace into the subgraph and merges the
    subgraph's output back via this reducer. Deduplicating identical entries
    (by node, model, summary, timestamp) preserves append-only semantics
    without duplicating parent trace rows on subgraph return.
    """
    combined: list[dict[str, Any]] = []
    seen: set[tuple[str, str | None, str, str]] = set()

    for item in [*(existing or []), *(new or [])]:
        if not isinstance(item, dict):
            continue
        key = (
            str(item.get("node", "")),
            item.get("model"),
            str(item.get("summary", "")),
            str(item.get("timestamp", "")),
        )
        if key in seen:
            continue
        seen.add(key)
        combined.append(item)

    return combined

"""Pure LangGraph state schema and trace helper.

LangGraph concepts taught in this module:
- **State**: A typed dictionary (`TypedDict`) representing the evolving memory of
  a graph execution. Every node reads fields from the state and returns a
  partial dict of updates.
- **Reducers**: Functions attached via `typing.Annotated[T, reducer]` that tell
  LangGraph *how* to merge a node's returned update into the existing state
  instead of blindly overwriting it. Here `operator.add` appends each node's
  trace list onto the existing trace list.
"""

from __future__ import annotations

import operator
from datetime import UTC, datetime
from typing import Annotated, Any, TypedDict


class EmailJobWatchState(TypedDict, total=False):
    """State schema for the Email Job Opportunity Watcher graph."""

    trace: Annotated[list[dict[str, Any]], operator.add]
    emails: list[dict[str, Any]]
    unseen_emails: list[dict[str, Any]]
    opportunities: list[dict[str, Any]]
    should_notify: bool
    assistant_message: str


def utc_now_iso() -> str:
    """Return the current UTC timestamp as an ISO-8601 string."""
    return datetime.now(UTC).isoformat()


def make_trace_entry(
    node: str,
    summary: str,
    model: str | None = None,
) -> dict[str, Any]:
    """Create a standardized execution trace entry."""
    return {
        "node": node,
        "model": model,
        "summary": summary,
        "timestamp": utc_now_iso(),
    }

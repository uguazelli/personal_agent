"""Shared LangGraph state schemas, reducers, and helper utilities.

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

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, TypedDict, TypeVar

import yaml
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel

TModel = TypeVar("TModel", bound=BaseModel)


def utc_now_iso() -> str:
    """Return the current UTC timestamp as an ISO-8601 string."""
    return datetime.now(UTC).isoformat()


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


def load_profile(path: str | Path | None = None) -> dict[str, Any]:
    """Load the user profile YAML defensively, returning sensible defaults."""
    default_profile: dict[str, Any] = {
        "name": "Developer",
        "summary": "Software engineer seeking relevant engineering roles.",
        "target_roles": [],
        "skills": [],
        "preferred_locations": [],
        "daily_jira_target_hours": 8.0,
    }
    if not path:
        return default_profile

    profile_path = Path(path)
    if not profile_path.exists():
        return default_profile

    raw = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return default_profile

    merged = dict(default_profile)
    merged.update(raw)
    return merged


def get_daily_jira_target_hours(profile: dict[str, Any]) -> float:
    """Extract the daily Jira target hours from profile config with fallbacks."""
    for key in ("daily_jira_target_hours", "daily_target_hours"):
        if key in profile and profile[key] is not None:
            return float(profile[key])

    jira_section = profile.get("jira")
    if isinstance(jira_section, dict):
        for key in ("daily_target_hours", "daily_hours"):
            if key in jira_section and jira_section[key] is not None:
                return float(jira_section[key])

    return 8.0


def safe_model_label(role: str, path: str | Path | None = None) -> str:
    """Return a display label for a role's configured model without crashing."""
    try:
        from src.config.models import get_model_label

        return get_model_label(role, path=path)
    except Exception:
        return role


def _extract_json_text(content: Any) -> str:
    """Extract JSON string from an AIMessage content payload or raw string."""
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict) and "text" in block:
                parts.append(str(block["text"]))
            else:
                parts.append(str(block))
        text = "\n".join(parts).strip()
    else:
        text = str(content).strip()

    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        return fenced.group(1).strip()
    return text


async def invoke_structured(
    llm: BaseChatModel,
    schema: type[TModel],
    messages: list[Any],
) -> TModel:
    """Invoke an LLM for Pydantic structured output, supporting stub LLMs.

    Production models support `.with_structured_output(schema)`. Minimal fake
    or stub chat models in unit tests may raise `NotImplementedError` or
    `AttributeError` there, in which case we fall back to `ainvoke` + JSON
    validation against `schema`.
    """
    try:
        structured = llm.with_structured_output(schema)
    except (AttributeError, NotImplementedError):
        raw = await llm.ainvoke(messages)
        content = getattr(raw, "content", raw)
        if isinstance(content, dict):
            return schema.model_validate(content)
        json_text = _extract_json_text(content)
        return schema.model_validate(json.loads(json_text))

    result = await structured.ainvoke(messages)
    if isinstance(result, schema):
        return result
    if isinstance(result, dict):
        return schema.model_validate(result)
    content = getattr(result, "content", result)
    if isinstance(content, dict):
        return schema.model_validate(content)
    return schema.model_validate(json.loads(_extract_json_text(content)))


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


class AgentState(TypedDict, total=False):
    """Top-level state schema for the supervisor graph."""

    messages: Annotated[list[AnyMessage], add_messages]
    trace: Annotated[list[dict[str, Any]], append_trace]
    source: str
    forced_intent: str | None
    intent: str | None
    assistant_message: str

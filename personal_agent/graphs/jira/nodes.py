"""Top-level node functions, schemas, and guardrails for the Jira subgraph.

LangGraph concepts taught in this module:
- **LLM + Deterministic Guardrail Pattern**: Use the LLM to *propose* structured
  worklog entries, then run a pure-Python `validate_proposal` node to enforce
  hard business rules (valid issue keys, positive hours, daily hour targets)
  before ever showing the proposal to a human or writing to Jira.
- **Editable Human-in-the-Loop (`interrupt()`)**: Present editable rows and
  validation warnings to the reviewer, then apply any human edits in
  `submit_worklogs` after `Command(resume=decision)`.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from personal_agent.agents_registry import resolve_prompt
from personal_agent.config.models import invoke_structured, safe_model_label
from personal_agent.config.settings import (
    Settings,
    get_daily_jira_target_hours,
    load_profile,
)
from personal_agent.integrations.base import JiraClient, JiraWorklogEntry
from personal_agent.state import JiraState, dump_item, make_trace_entry


@dataclass(frozen=True)
class JiraDeps:
    """Explicit dependencies injected into Jira node functions."""

    jira_client: JiraClient
    resolve_llm: Callable[[str], BaseChatModel]
    settings: Settings
    model_overrides_provider: Callable[[], dict[str, Any]] | None = None
    prompt_overrides_provider: Callable[[], dict[str, str]] | None = None


class ProposedWorklogItem(BaseModel):
    """Structured worklog suggestion returned by the `jira_planner` model."""

    issue_key: str
    hours: float
    comment: str


class JiraProposalOutput(BaseModel):
    """Combined structured output for the `propose_worklogs` node."""

    entries: list[ProposedWorklogItem] = Field(default_factory=list)
    summary: str = ""


def _today_in_tz(tz_name: str) -> str:
    """Return today's date string (YYYY-MM-DD) in the configured timezone."""
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo("UTC")
    return datetime.now(tz).date().isoformat()


def _validate_single_entry(
    entry: dict[str, Any],
    known_keys: set[str],
) -> tuple[bool, list[str], list[str]]:
    """Deterministically validate one worklog entry.

    Returns `(is_valid, errors, warnings)`.
    """
    errors: list[str] = []
    warnings: list[str] = []

    issue_key = str(entry.get("issue_key", "")).strip()
    if not issue_key or issue_key not in known_keys:
        errors.append(f"Rejected unknown issue key '{issue_key or '<empty>'}'.")

    try:
        hours = float(entry.get("hours", 0))
    except (TypeError, ValueError):
        errors.append(f"Rejected non-numeric hours for '{issue_key}'.")
        return False, errors, warnings

    if not math.isfinite(hours) or hours <= 0:
        errors.append(f"Rejected non-positive hours ({hours}) for '{issue_key}'.")

    if not str(entry.get("comment", "")).strip():
        warnings.append(f"Entry for '{issue_key}' has an empty worklog comment.")

    return len(errors) == 0, errors, warnings


def fetch_jira_context(state: JiraState, *, deps: JiraDeps) -> dict[str, Any]:
    """Fetch assigned Jira issues, today's logged worklogs, and daily target."""
    profile = load_profile(deps.settings.profile_config_path)
    daily_target = get_daily_jira_target_hours(profile)
    target_date = state.get("target_date") or _today_in_tz(deps.settings.timezone)

    issues = [dump_item(i) for i in deps.jira_client.get_my_issues()]
    existing_worklogs = [
        dump_item(w) for w in deps.jira_client.get_worklogs_for_date(target_date)
    ]
    existing_hours = round(
        sum(float(w.get("hours", 0.0)) for w in existing_worklogs),
        2,
    )
    remaining_hours = max(0.0, round(daily_target - existing_hours, 2))

    summary = (
        f"Loaded {len(issues)} Jira issue(s) for {target_date}. "
        f"Logged: {existing_hours:.2f}h / {daily_target:.2f}h target "
        f"(remaining: {remaining_hours:.2f}h)."
    )
    return {
        "target_date": target_date,
        "daily_target_hours": daily_target,
        "existing_hours": existing_hours,
        "remaining_hours": remaining_hours,
        "issues": issues,
        "existing_worklogs": existing_worklogs,
        "trace": [make_trace_entry("fetch_jira_context", summary)],
    }


async def propose_worklogs(state: JiraState, *, deps: JiraDeps) -> dict[str, Any]:
    """Use the jira_planner LLM role to draft entries toward remaining daily hours."""
    issues = state.get("issues") or []
    existing_worklogs = state.get("existing_worklogs") or []
    target_date = state.get("target_date") or _today_in_tz(deps.settings.timezone)
    daily_target = float(state.get("daily_target_hours", 8.0))
    existing_hours = float(state.get("existing_hours", 0.0))
    remaining_hours = float(state.get("remaining_hours", daily_target))

    model_overrides = (
        deps.model_overrides_provider() if deps.model_overrides_provider else None
    )
    prompt_overrides = (
        deps.prompt_overrides_provider() if deps.prompt_overrides_provider else None
    )
    model_label = safe_model_label(
        "jira_planner",
        deps.settings.models_config_path,
        overrides=model_overrides,
    )
    llm = deps.resolve_llm("jira_planner")
    prompt_messages = [
        SystemMessage(content=resolve_prompt("jira_planner", prompt_overrides)),
        HumanMessage(
            content=json.dumps(
                {
                    "date": target_date,
                    "daily_target_hours": daily_target,
                    "already_logged_hours": existing_hours,
                    "remaining_hours": remaining_hours,
                    "assigned_issues": issues,
                    "existing_worklogs": existing_worklogs,
                },
                ensure_ascii=False,
                default=str,
            )
        ),
    ]
    result = await invoke_structured(llm, JiraProposalOutput, prompt_messages)

    proposed_entries = [
        {
            "id": f"wl:{idx + 1}:{item.issue_key}",
            "issue_key": item.issue_key.strip(),
            "hours": float(item.hours),
            "comment": item.comment.strip(),
            "date": target_date,
        }
        for idx, item in enumerate(result.entries)
    ]
    total_proposed = round(sum(e["hours"] for e in proposed_entries), 2)
    summary = (
        f"Proposed {len(proposed_entries)} worklog entry(ies) "
        f"totaling {total_proposed:.2f}h."
    )
    return {
        "proposed_entries": proposed_entries,
        "trace": [make_trace_entry("propose_worklogs", summary, model=model_label)],
    }


def validate_proposal(state: JiraState) -> dict[str, Any]:
    """Deterministic Python guardrail validating LLM-proposed worklog entries."""
    known_keys = {str(i.get("key", "")).strip() for i in (state.get("issues") or [])}
    daily_target = float(state.get("daily_target_hours", 8.0))
    existing_hours = float(state.get("existing_hours", 0.0))
    raw_entries = state.get("proposed_entries") or []

    valid_entries: list[dict[str, Any]] = []
    errors: list[str] = []
    warnings: list[str] = []

    for entry in raw_entries:
        is_valid, entry_errors, entry_warnings = _validate_single_entry(entry, known_keys)
        errors.extend(entry_errors)
        warnings.extend(entry_warnings)
        if is_valid:
            valid_entries.append({**entry, "hours": round(float(entry["hours"]), 2)})

    proposed_total = round(sum(e["hours"] for e in valid_entries), 2)
    projected_total = round(existing_hours + proposed_total, 2)
    if projected_total > daily_target:
        warnings.append(
            f"Proposed total ({projected_total:.2f}h including {existing_hours:.2f}h "
            f"already logged) exceeds daily target of {daily_target:.2f}h."
        )

    # Surface rejected-entry guardrail errors in warnings as well so the
    # HITL interrupt payload always highlights every flagged problem.
    combined_warnings = [*errors, *warnings]
    summary = (
        f"Guardrail kept {len(valid_entries)} valid entry(ies) ({proposed_total:.2f}h), "
        f"rejected {len(errors)} invalid entry(ies), with {len(combined_warnings)} warning(s)."
    )
    return {
        "proposed_entries": valid_entries,
        "validation_errors": errors,
        "validation_warnings": combined_warnings,
        "trace": [make_trace_entry("validate_proposal", summary)],
    }


def human_review(state: JiraState, *, deps: JiraDeps) -> dict[str, Any]:
    """Pause execution for human review and optional editing of worklog rows."""
    target_date = state.get("target_date") or _today_in_tz(deps.settings.timezone)
    entries = state.get("proposed_entries") or []
    warnings = state.get("validation_warnings") or []
    total_hours = round(sum(float(e.get("hours", 0.0)) for e in entries), 2)

    payload = {
        "type": "jira_worklog_approval",
        "summary": (
            f"{len(entries)} Jira worklog entry(ies) totaling {total_hours:.2f}h "
            f"for {target_date} are ready for your review."
        ),
        "date": target_date,
        "warnings": list(warnings),
        "entries": list(entries),
    }
    decision = interrupt(payload)
    if not isinstance(decision, dict):
        decision = {"approved": bool(decision)}

    return {
        "approval_decision": decision,
        "trace": [make_trace_entry("human_review", "Received human worklog decision.")],
    }


def submit_worklogs(state: JiraState, *, deps: JiraDeps) -> dict[str, Any]:
    """Write approved (and edited) worklog entries to Jira, re-validating inputs."""
    decision = state.get("approval_decision") or {}
    if decision.get("approved") is False:
        msg = "Jira worklog proposal was rejected. No hours were logged."
        return {
            "submitted_entries": [],
            "assistant_message": msg,
            "messages": [AIMessage(content=msg)],
            "trace": [make_trace_entry("submit_worklogs", msg)],
        }

    target_date = state.get("target_date") or _today_in_tz(deps.settings.timezone)
    known_keys = {str(i.get("key", "")).strip() for i in (state.get("issues") or [])}
    entries_to_submit = (
        decision["entries"]
        if isinstance(decision.get("entries"), list)
        else (state.get("proposed_entries") or [])
    )

    if not decision.get("approved", False) and not isinstance(decision.get("entries"), list):
        msg = "Jira worklog proposal was not approved. No hours were logged."
        return {
            "submitted_entries": [],
            "assistant_message": msg,
            "messages": [AIMessage(content=msg)],
            "trace": [make_trace_entry("submit_worklogs", msg)],
        }

    submitted: list[dict[str, Any]] = []
    skipped_reasons: list[str] = []

    for raw_entry in entries_to_submit:
        if not isinstance(raw_entry, dict):
            continue
        is_valid, entry_errors, _ = _validate_single_entry(raw_entry, known_keys)
        if not is_valid:
            skipped_reasons.extend(entry_errors)
            continue

        entry = JiraWorklogEntry(
            issue_key=str(raw_entry["issue_key"]).strip(),
            hours=round(float(raw_entry["hours"]), 2),
            comment=str(raw_entry.get("comment", "")).strip(),
            date=str(raw_entry.get("date") or target_date),
        )
        deps.jira_client.log_worklog(entry)
        submitted.append(entry.model_dump())

    total_logged = round(sum(item["hours"] for item in submitted), 2)
    msg = (
        f"Logged {len(submitted)} Jira worklog entry(ies) totaling "
        f"{total_logged:.2f}h for {target_date}."
    )
    if skipped_reasons:
        msg += f" Skipped {len(skipped_reasons)} invalid row(s): {' '.join(skipped_reasons)}"

    return {
        "submitted_entries": submitted,
        "assistant_message": msg,
        "messages": [AIMessage(content=msg)],
        "trace": [make_trace_entry("submit_worklogs", msg)],
    }

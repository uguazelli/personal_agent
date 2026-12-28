"""Top-level node functions and schemas for the Email Job Opportunity Watcher.

LangGraph concepts taught in this module:
- **Cost-Aware Short-Circuiting**: `filter_seen` skips emails already checked
  in SQLite, and `classify_opportunities` skips the LLM call completely when no
  unseen emails remain.
- **Structured Output**: Constrains the `triage` LLM role with Pydantic schemas
  (`JobOpportunityBatch`) so downstream routing is deterministic.
- **Silent-When-Empty Notifications**: Only sets `should_notify=True` when at
  least one genuine job opportunity is detected, avoiding noisy cron alerts.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from personal_agent.config.models import invoke_structured, safe_model_label
from personal_agent.config.settings import Settings, load_profile
from personal_agent.integrations.base import EmailClient
from personal_agent.state import EmailJobWatchState, dump_item, make_trace_entry

JOB_WATCH_PROMPT = (
    "You are a sharp recruiting-signal filter inspecting unread emails for a candidate.\n"
    "For each email, decide whether it is a genuine job opportunity (recruiter outreach, "
    "hiring-manager message, interview invite, referral lead, or targeted job alert matching "
    "the user's profile).\n"
    "Ignore newsletters, receipts, marketing spam, generic digests, and rejection notices.\n"
    "For every email marked is_job_opportunity=true, extract company, role, score (0-100 fit "
    "against the user profile), and a concise 1-sentence reason grounded in the email & profile.\n"
    "Return JSON matching JobOpportunityBatch."
)


@dataclass(frozen=True)
class EmailJobWatchDeps:
    """Explicit dependencies injected into Email Job Watch node functions."""

    email_client: EmailClient
    resolve_llm: Callable[[str], BaseChatModel]
    settings: Settings
    is_seen: Callable[[str], bool]
    mark_seen: Callable[[list[str]], None]
    model_overrides_provider: Callable[[], dict[str, Any]] | None = None
    prompt_overrides_provider: Callable[[], dict[str, str]] | None = None


class JobOpportunityDecision(BaseModel):
    """Structured job-opportunity evaluation for a single unread email."""

    email_id: str
    is_job_opportunity: bool
    company: str = ""
    role: str = ""
    score: int = Field(default=0, ge=0, le=100)
    reason: str = ""


class JobOpportunityBatch(BaseModel):
    """Combined structured output for the `classify_opportunities` node."""

    decisions: list[JobOpportunityDecision] = Field(default_factory=list)


def fetch_unread(state: EmailJobWatchState, *, deps: EmailJobWatchDeps) -> dict[str, Any]:
    """Load unread emails from the configured `EmailClient`."""
    emails = [dump_item(e) for e in deps.email_client.list_unread()]
    summary = f"Fetched {len(emails)} unread email(s)."
    return {
        "emails": emails,
        "trace": [make_trace_entry("fetch_unread", summary)],
    }


def filter_seen(state: EmailJobWatchState, *, deps: EmailJobWatchDeps) -> dict[str, Any]:
    """Exclude email IDs that were already checked and recorded in SQLite."""
    emails = state.get("emails") or []
    unseen = [e for e in emails if not deps.is_seen(str(e.get("id", "")))]
    skipped = len(emails) - len(unseen)
    summary = f"{len(unseen)} new email(s) to check ({skipped} already seen)."
    return {
        "unseen_emails": unseen,
        "trace": [make_trace_entry("filter_seen", summary)],
    }


async def classify_opportunities(
    state: EmailJobWatchState,
    *,
    deps: EmailJobWatchDeps,
) -> dict[str, Any]:
    """Classify unseen emails for job opportunities against config/profile.yaml."""
    unseen = state.get("unseen_emails") or []
    model_overrides = (
        deps.model_overrides_provider() if deps.model_overrides_provider else None
    )
    prompt_overrides = (
        deps.prompt_overrides_provider() if deps.prompt_overrides_provider else None
    )
    model_label = safe_model_label(
        "triage",
        deps.settings.models_config_path,
        overrides=model_overrides,
    )

    if not unseen:
        msg = "No new unread emails to inspect for job opportunities."
        return {
            "opportunities": [],
            "should_notify": False,
            "assistant_message": msg,
            "messages": [AIMessage(content=msg)],
            "trace": [make_trace_entry("classify_opportunities", msg, model=model_label)],
        }

    profile = load_profile(deps.settings.profile_config_path)
    llm = deps.resolve_llm("triage")
    prompt_messages = [
        SystemMessage(content=resolve_job_watch_prompt(prompt_overrides)),
        HumanMessage(
            content=json.dumps(
                {
                    "profile": profile,
                    "emails": unseen,
                },
                ensure_ascii=False,
                default=str,
            )
        ),
    ]
    result = await invoke_structured(llm, JobOpportunityBatch, prompt_messages)

    emails_by_id = {str(e.get("id", "")): e for e in unseen}
    opportunities: list[dict[str, Any]] = []
    for dec in result.decisions:
        if not dec.is_job_opportunity:
            continue
        original = emails_by_id.get(dec.email_id, {})
        opportunities.append(
            {
                "email_id": dec.email_id,
                "sender": str(original.get("sender", "")),
                "subject": str(original.get("subject", "")),
                "received_at": str(original.get("received_at", "")),
                "company": dec.company.strip(),
                "role": dec.role.strip(),
                "score": int(dec.score),
                "reason": dec.reason.strip(),
            }
        )

    opportunities.sort(key=lambda item: item["score"], reverse=True)

    # Mark all inspected unseen emails as seen so non-job mail is not re-evaluated.
    inspected_ids = [str(e["id"]) for e in unseen if e.get("id")]
    if inspected_ids:
        deps.mark_seen(inspected_ids)

    summary = (
        f"Checked {len(unseen)} new email(s); found {len(opportunities)} job opportunity(ies)."
    )
    updates: dict[str, Any] = {
        "opportunities": opportunities,
        "should_notify": bool(opportunities),
        "trace": [make_trace_entry("classify_opportunities", summary, model=model_label)],
    }
    if not opportunities:
        msg = f"{summary} Staying silent."
        updates["assistant_message"] = msg
        updates["messages"] = [AIMessage(content=msg)]

    return updates


def route_after_classify(
    state: EmailJobWatchState,
) -> Literal["format_notification", "__end__"]:
    """Conditional edge: format a notification only when opportunities exist."""
    if state.get("opportunities"):
        return "format_notification"
    return "__end__"


def format_notification(
    state: EmailJobWatchState,
    *,
    deps: EmailJobWatchDeps,  # noqa: ARG001
) -> dict[str, Any]:
    """Build a readable plain-text summary (Telegram formats HTML separately)."""
    opportunities = state.get("opportunities") or []
    count = len(opportunities)
    header = (
        f"{count} new job opportunity detected!"
        if count == 1
        else f"{count} new job opportunities detected!"
    )
    lines = [header]
    for item in opportunities:
        title = item.get("role") or item.get("subject") or "Role unspecified"
        company = item.get("company") or "Unknown company"
        score = item.get("score", 0)
        lines.append(f"\n• {title} @ {company} (Fit: {score}/100)")
        if item.get("sender"):
            lines.append(f"  From: {item['sender']}")
        if item.get("subject"):
            lines.append(f"  Subject: {item['subject']}")
        if item.get("reason"):
            lines.append(f"  Why: {item['reason']}")

    msg = "\n".join(lines)
    return {
        "should_notify": True,
        "assistant_message": msg,
        "messages": [AIMessage(content=msg)],
        "trace": [
            make_trace_entry(
                "format_notification",
                f"Prepared alert for {count} job opportunity(ies).",
            )
        ],
    }


def resolve_job_watch_prompt(overrides: dict[str, str] | None = None) -> str:
    """Return the active prompt for `job_watch`, falling back to `JOB_WATCH_PROMPT`."""
    if overrides:
        custom = overrides.get("job_watch")
        if isinstance(custom, str) and custom.strip():
            return custom.strip()
    return JOB_WATCH_PROMPT

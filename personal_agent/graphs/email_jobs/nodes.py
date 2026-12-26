"""Top-level node functions and schemas for the Email & Jobs subgraph.

LangGraph concepts taught in this module:
- **Structured Output**: Constraining LLM responses with Pydantic schemas so
  downstream conditional edges and nodes get deterministic, typed data.
- **Testable Top-Level Nodes**: Each node is a plain top-level function taking
  `(state, *, deps)` rather than a deeply nested closure, so you can read or
  unit-test any single step directly.
- **Human-in-the-Loop (`interrupt()`)**: Pausing graph execution right before
  irreversible external actions (sending emails or submitting job applications).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from personal_agent.agents_registry import resolve_prompt
from personal_agent.config.models import invoke_structured, safe_model_label
from personal_agent.config.settings import Settings, load_profile
from personal_agent.integrations.base import (
    EmailClient,
    EmailDraft,
    JobApplicationDraft,
    JobsClient,
)
from personal_agent.state import EmailJobsState, dump_item, make_trace_entry


@dataclass(frozen=True)
class EmailJobsDeps:
    """Explicit dependencies injected into Email & Jobs node functions."""

    email_client: EmailClient
    jobs_client: JobsClient
    resolve_llm: Callable[[str], BaseChatModel]
    settings: Settings
    model_overrides_provider: Callable[[], dict[str, Any]] | None = None
    prompt_overrides_provider: Callable[[], dict[str, str]] | None = None


class EmailTriageDecision(BaseModel):
    """Structured triage decision for a single unread email."""

    email_id: str
    classification: Literal["ignore", "reply", "job_lead"]
    reason: str
    priority: Literal["low", "medium", "high"] = "medium"


class JobScoreDecision(BaseModel):
    """Structured fit evaluation for a single job listing."""

    job_id: str
    score: int = Field(ge=0, le=100)
    recommended: bool
    reason: str


class EmailJobsTriageOutput(BaseModel):
    """Combined structured output for the `triage_and_score` node."""

    emails: list[EmailTriageDecision] = Field(default_factory=list)
    jobs: list[JobScoreDecision] = Field(default_factory=list)


class EmailReplyDraftItem(BaseModel):
    """Structured draft reply for an actionable email."""

    email_id: str
    to: str
    subject: str
    body: str
    rationale: str = ""


class JobApplicationDraftItem(BaseModel):
    """Structured application cover note for a recommended job listing."""

    job_id: str
    company: str
    title: str
    cover_note: str
    rationale: str = ""


class DraftActionsOutput(BaseModel):
    """Combined structured output for the `draft_actions` node."""

    email_drafts: list[EmailReplyDraftItem] = Field(default_factory=list)
    job_drafts: list[JobApplicationDraftItem] = Field(default_factory=list)


def fetch_items(state: EmailJobsState, *, deps: EmailJobsDeps) -> dict[str, Any]:
    """Load unread emails and open job listings from the configured clients."""
    unread_emails = [dump_item(e) for e in deps.email_client.list_unread()]
    raw_jobs = deps.jobs_client.list_matching_jobs()

    jobs = [dump_item(j) for j in raw_jobs if not getattr(j, "applied", False)]
    summary = (
        f"Fetched {len(unread_emails)} unread email(s) and "
        f"{len(jobs)} unapplied job listing(s)."
    )
    return {
        "emails": unread_emails,
        "jobs": jobs,
        "trace": [make_trace_entry("fetch_items", summary)],
    }


async def triage_and_score(state: EmailJobsState, *, deps: EmailJobsDeps) -> dict[str, Any]:
    """Classify unread emails and score jobs against config/profile.yaml."""
    emails = state.get("emails") or []
    jobs = state.get("jobs") or []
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

    if not emails and not jobs:
        msg = "No unread emails or open job listings to review right now."
        return {
            "triage_results": [],
            "job_scores": [],
            "assistant_message": msg,
            "messages": [AIMessage(content=msg)],
            "trace": [make_trace_entry("triage_and_score", msg, model=model_label)],
        }

    profile = load_profile(deps.settings.profile_config_path)
    llm = deps.resolve_llm("triage")
    prompt_messages = [
        SystemMessage(content=resolve_prompt("triage", prompt_overrides)),
        HumanMessage(
            content=json.dumps(
                {
                    "profile": profile,
                    "unread_emails": emails,
                    "job_listings": jobs,
                },
                ensure_ascii=False,
                default=str,
            )
        ),
    ]
    result = await invoke_structured(llm, EmailJobsTriageOutput, prompt_messages)

    triage_results = [item.model_dump() for item in result.emails]
    job_scores = [item.model_dump() for item in result.jobs]

    actionable_emails = sum(
        1 for item in triage_results if item["classification"] in ("reply", "job_lead")
    )
    recommended_jobs = sum(1 for item in job_scores if item["recommended"])
    summary = (
        f"Triaged {len(triage_results)} email(s) ({actionable_emails} actionable) "
        f"and scored {len(job_scores)} job(s) ({recommended_jobs} recommended)."
    )

    updates: dict[str, Any] = {
        "triage_results": triage_results,
        "job_scores": job_scores,
        "trace": [make_trace_entry("triage_and_score", summary, model=model_label)],
    }
    if actionable_emails == 0 and recommended_jobs == 0:
        msg = (
            f"{summary} No replies or job applications were drafted, "
            "so nothing needs your approval."
        )
        updates["assistant_message"] = msg
        updates["messages"] = [AIMessage(content=msg)]

    return updates


def route_after_triage(state: EmailJobsState) -> Literal["draft_actions", "__end__"]:
    """Conditional edge: draft only if there is at least one actionable item."""
    has_actionable_email = any(
        item.get("classification") in ("reply", "job_lead")
        for item in (state.get("triage_results") or [])
    )
    has_recommended_job = any(
        bool(item.get("recommended")) for item in (state.get("job_scores") or [])
    )
    if has_actionable_email or has_recommended_job:
        return "draft_actions"
    return "__end__"


async def draft_actions(state: EmailJobsState, *, deps: EmailJobsDeps) -> dict[str, Any]:
    """Draft email replies and job application cover notes for human review."""
    profile = load_profile(deps.settings.profile_config_path)
    emails_by_id = {str(e["id"]): e for e in (state.get("emails") or [])}
    jobs_by_id = {str(j["id"]): j for j in (state.get("jobs") or [])}

    triage_by_id = {str(t["email_id"]): t for t in (state.get("triage_results") or [])}
    scores_by_id = {str(s["job_id"]): s for s in (state.get("job_scores") or [])}

    actionable_emails = [
        {"email": emails_by_id[eid], "triage": triage_by_id[eid]}
        for eid in triage_by_id
        if eid in emails_by_id
        and triage_by_id[eid].get("classification") in ("reply", "job_lead")
    ]
    recommended_jobs = [
        {"job": jobs_by_id[jid], "score": scores_by_id[jid]}
        for jid in scores_by_id
        if jid in jobs_by_id and scores_by_id[jid].get("recommended")
    ]

    model_overrides = (
        deps.model_overrides_provider() if deps.model_overrides_provider else None
    )
    prompt_overrides = (
        deps.prompt_overrides_provider() if deps.prompt_overrides_provider else None
    )
    model_label = safe_model_label(
        "writer",
        deps.settings.models_config_path,
        overrides=model_overrides,
    )
    llm = deps.resolve_llm("writer")
    prompt_messages = [
        SystemMessage(content=resolve_prompt("writer", prompt_overrides)),
        HumanMessage(
            content=json.dumps(
                {
                    "profile": profile,
                    "actionable_emails": actionable_emails,
                    "recommended_jobs": recommended_jobs,
                },
                ensure_ascii=False,
                default=str,
            )
        ),
    ]
    result = await invoke_structured(llm, DraftActionsOutput, prompt_messages)

    draft_items: list[dict[str, Any]] = []
    for draft in result.email_drafts:
        triage_info = triage_by_id.get(draft.email_id, {})
        original = emails_by_id.get(draft.email_id, {})
        draft_items.append(
            {
                "id": f"email:{draft.email_id}",
                "kind": "email_reply",
                "email_id": draft.email_id,
                "to": draft.to or original.get("sender", ""),
                "subject": draft.subject or f"Re: {original.get('subject', '')}",
                "body": draft.body,
                "classification": triage_info.get("classification", "reply"),
                "reason": draft.rationale or triage_info.get("reason", ""),
            }
        )

    for app in result.job_drafts:
        score_info = scores_by_id.get(app.job_id, {})
        original_job = jobs_by_id.get(app.job_id, {})
        draft_items.append(
            {
                "id": f"job:{app.job_id}",
                "kind": "job_application",
                "job_id": app.job_id,
                "company": app.company or original_job.get("company", ""),
                "title": app.title or original_job.get("title", ""),
                "cover_note": app.cover_note,
                "score": score_info.get("score"),
                "reason": app.rationale or score_info.get("reason", ""),
            }
        )

    summary = (
        f"Drafted {len(result.email_drafts)} email reply(ies) and "
        f"{len(result.job_drafts)} job application(s) for review."
    )
    return {
        "draft_items": draft_items,
        "trace": [make_trace_entry("draft_actions", summary, model=model_label)],
    }


def human_review(state: EmailJobsState) -> dict[str, Any]:
    """Pause execution and request human approval before executing any action.

    Keep this node side-effect free before `interrupt()`, because LangGraph
    re-runs it from the start when `Command(resume=decision)` arrives.
    """
    draft_items = state.get("draft_items") or []
    email_count = sum(1 for item in draft_items if item.get("kind") == "email_reply")
    job_count = sum(1 for item in draft_items if item.get("kind") == "job_application")

    payload = {
        "type": "email_jobs_approval",
        "summary": (
            f"{email_count} email reply draft(s) and {job_count} job application draft(s) "
            "are waiting for your review."
        ),
        "items": draft_items,
    }
    decision = interrupt(payload)
    if not isinstance(decision, dict):
        decision = {"approved": bool(decision)}

    return {
        "approval_decision": decision,
        "trace": [make_trace_entry("human_review", "Received human approval decision.")],
    }


def execute_actions(state: EmailJobsState, *, deps: EmailJobsDeps) -> dict[str, Any]:
    """Apply ONLY approved items (with any human edits) via Email/Jobs clients."""
    draft_items = state.get("draft_items") or []
    decision = state.get("approval_decision") or {}

    raw_item_decisions = decision.get("items")
    has_item_decisions = isinstance(raw_item_decisions, list)

    if not has_item_decisions and decision.get("approved") is False:
        msg = (
            "All proposed email replies and job applications were rejected. "
            "No external actions were taken."
        )
        return {
            "executed_actions": [],
            "assistant_message": msg,
            "messages": [AIMessage(content=msg)],
            "trace": [make_trace_entry("execute_actions", msg)],
        }

    decisions_by_id: dict[str, dict[str, Any]] = {}
    if has_item_decisions:
        for entry in raw_item_decisions:
            if isinstance(entry, dict) and entry.get("id") is not None:
                decisions_by_id[str(entry["id"])] = entry

    executed: list[dict[str, Any]] = []
    skipped_count = 0

    for item in draft_items:
        item_id = str(item["id"])
        if has_item_decisions:
            item_decision = decisions_by_id.get(item_id)
            if not item_decision or not item_decision.get("approved"):
                skipped_count += 1
                continue
        else:
            if not decision.get("approved", False):
                skipped_count += 1
                continue
            item_decision = {}

        kind = item.get("kind")
        if kind == "email_reply":
            draft = EmailDraft(
                email_id=str(item["email_id"]),
                to=str(item_decision.get("to") or item["to"]),
                subject=str(item_decision.get("subject") or item["subject"]),
                body=str(item_decision.get("body") or item["body"]),
            )
            deps.email_client.send_email(draft)
            executed.append(
                {
                    "id": item_id,
                    "kind": "email_reply",
                    "to": draft.to,
                    "subject": draft.subject,
                }
            )
        elif kind == "job_application":
            app_draft = JobApplicationDraft(
                job_id=str(item["job_id"]),
                company=str(item_decision.get("company") or item["company"]),
                title=str(item_decision.get("title") or item["title"]),
                cover_note=str(item_decision.get("cover_note") or item["cover_note"]),
            )
            deps.jobs_client.submit_application(app_draft)
            executed.append(
                {
                    "id": item_id,
                    "kind": "job_application",
                    "company": app_draft.company,
                    "title": app_draft.title,
                }
            )

    sent_emails = sum(1 for a in executed if a["kind"] == "email_reply")
    submitted_apps = sum(1 for a in executed if a["kind"] == "job_application")
    msg = (
        f"Completed review: sent {sent_emails} email reply(ies), "
        f"submitted {submitted_apps} job application(s), and skipped {skipped_count} item(s)."
    )
    return {
        "executed_actions": executed,
        "assistant_message": msg,
        "messages": [AIMessage(content=msg)],
        "trace": [make_trace_entry("execute_actions", msg)],
    }

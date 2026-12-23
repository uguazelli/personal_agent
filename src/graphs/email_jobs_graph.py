"""Email triage & job application subgraph with human-in-the-loop approval.

LangGraph concepts taught in this module:
- **Subgraph**: A self-contained `StateGraph` compiled independently so it can
  be tested in isolation or embedded as a single node inside the supervisor.
- **Structured Output**: Constraining LLM responses with Pydantic schemas so
  downstream conditional edges and nodes get deterministic, typed data.
- **Conditional Edges**: Dynamically branching to `draft_actions` only when
  actionable emails or recommended jobs exist; otherwise ending early.
- **Human-in-the-Loop (`interrupt()`)**: Pausing graph execution right before
  irreversible external actions (sending emails or submitting job applications).
  When resumed with `Command(resume=decision)`, LangGraph replays the
  `human_review` node from the top and returns `decision` from `interrupt()`.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from src.config.models import get_llm
from src.config.settings import Settings, get_settings
from src.integrations.base import EmailClient, EmailDraft, JobApplicationDraft, JobsClient
from src.state import (
    EmailJobsState,
    invoke_structured,
    load_profile,
    make_trace_entry,
    safe_model_label,
)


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


def _dump_item(item: Any) -> dict[str, Any]:
    """Serialize a Pydantic model or plain dict into a JSON-safe dict."""
    if hasattr(item, "model_dump"):
        return item.model_dump()
    return dict(item)


def build_email_jobs_graph(
    *,
    email_client: EmailClient,
    jobs_client: JobsClient,
    llm_factory: Callable[[str], BaseChatModel] | None = None,
    settings: Settings | None = None,
    checkpointer: Any | None = None,
):
    """Build and compile the Email & Jobs subgraph.

    Flow:
        START -> fetch_items -> triage_and_score
              --(actionable items?)--> draft_actions -> human_review -> execute_actions -> END
              --(nothing actionable)--> END
    """
    active_settings = settings or get_settings()
    resolve_llm = llm_factory or (lambda role: get_llm(role, settings=active_settings))

    def fetch_items(state: EmailJobsState) -> dict[str, Any]:
        """Load unread emails and open job listings from the configured clients."""
        unread_emails = [_dump_item(e) for e in email_client.list_unread()]
        raw_jobs = jobs_client.list_matching_jobs()

        jobs = [_dump_item(j) for j in raw_jobs if not getattr(j, "applied", False)]
        summary = (
            f"Fetched {len(unread_emails)} unread email(s) and "
            f"{len(jobs)} unapplied job listing(s)."
        )
        return {
            "emails": unread_emails,
            "jobs": jobs,
            "trace": [make_trace_entry("fetch_items", summary)],
        }

    async def triage_and_score(state: EmailJobsState) -> dict[str, Any]:
        """Classify unread emails and score jobs against config/profile.yaml."""
        emails = state.get("emails") or []
        jobs = state.get("jobs") or []
        model_label = safe_model_label("triage", active_settings.models_config_path)

        if not emails and not jobs:
            msg = "No unread emails or open job listings to review right now."
            return {
                "triage_results": [],
                "job_scores": [],
                "assistant_message": msg,
                "messages": [AIMessage(content=msg)],
                "trace": [make_trace_entry("triage_and_score", msg, model=model_label)],
            }

        profile = load_profile(active_settings.profile_config_path)
        llm = resolve_llm("triage")
        prompt_messages = [
            SystemMessage(
                content=(
                    "You are an executive assistant triaging emails and scoring job listings.\n"
                    "Classify each email as 'ignore', 'reply', or 'job_lead'.\n"
                    "Score each job listing from 0 to 100 against the user profile and mark "
                    "'recommended=true' when it is a strong match.\n"
                    "Return JSON matching EmailJobsTriageOutput."
                )
            ),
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

    async def draft_actions(state: EmailJobsState) -> dict[str, Any]:
        """Draft email replies and job application cover notes for human review."""
        profile = load_profile(active_settings.profile_config_path)
        emails_by_id = {str(e["id"]): e for e in (state.get("emails") or [])}
        jobs_by_id = {str(j["id"]): j for j in (state.get("jobs") or [])}

        triage_by_id = {str(t["email_id"]): t for t in (state.get("triage_results") or [])}
        scores_by_id = {str(s["job_id"]): s for s in (state.get("job_scores") or [])}

        actionable_emails = [
            {
                "email": emails_by_id[eid],
                "triage": triage_by_id[eid],
            }
            for eid in triage_by_id
            if eid in emails_by_id
            and triage_by_id[eid].get("classification") in ("reply", "job_lead")
        ]
        recommended_jobs = [
            {
                "job": jobs_by_id[jid],
                "score": scores_by_id[jid],
            }
            for jid in scores_by_id
            if jid in jobs_by_id and scores_by_id[jid].get("recommended")
        ]

        model_label = safe_model_label("writer", active_settings.models_config_path)
        llm = resolve_llm("writer")
        prompt_messages = [
            SystemMessage(
                content=(
                    "You are a concise, natural writing assistant drafting email replies "
                    "and tailored job application cover notes on the user's behalf.\n"
                    "Only draft items listed in actionable_emails and recommended_jobs.\n"
                    "Do not invent facts not grounded in the user profile.\n"
                    "Return JSON matching DraftActionsOutput."
                )
            ),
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

    def execute_actions(state: EmailJobsState) -> dict[str, Any]:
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
                email_client.send_email(draft)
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
                jobs_client.submit_application(app_draft)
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

    builder = StateGraph(EmailJobsState)
    builder.add_node("fetch_items", fetch_items)
    builder.add_node("triage_and_score", triage_and_score)
    builder.add_node("draft_actions", draft_actions)
    builder.add_node("human_review", human_review)
    builder.add_node("execute_actions", execute_actions)

    builder.add_edge(START, "fetch_items")
    builder.add_edge("fetch_items", "triage_and_score")
    builder.add_conditional_edges(
        "triage_and_score",
        route_after_triage,
        {"draft_actions": "draft_actions", "__end__": END},
    )
    builder.add_edge("draft_actions", "human_review")
    builder.add_edge("human_review", "execute_actions")
    builder.add_edge("execute_actions", END)

    return builder.compile(checkpointer=checkpointer)

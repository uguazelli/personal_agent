"""Single source of truth for agent definitions, default prompts, and tool listings.

Keeping prompt constants and agent metadata here guarantees that what the
dashboard's **Agents** view displays (and lets the user override) is exactly
what the LangGraph nodes send to each LLM role.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from personal_agent.tools import build_email_tools, build_jira_tools

SUPERVISOR_PROMPT = (
    "You are the routing supervisor for a personal productivity assistant.\n"
    "Choose exactly one intent for the user's latest message:\n"
    "- 'email_jobs': triaging emails to draft/send replies or reviewing "
    "and applying to job listings.\n"
    "- 'email_job_watch': checking unread emails specifically to detect and "
    "notify about new job opportunities (read-only, no drafting).\n"
    "- 'jira_hours': drafting, proposing, or logging daily Jira worklog hours.\n"
    "- 'direct_chat': general questions, greetings, or quick read-only lookups "
    "(e.g., listing assigned Jira tickets or summarizing unread emails).\n"
    "Return JSON matching SupervisorRoute."
)

DIRECT_CHAT_PROMPT = (
    "You are a concise, helpful personal assistant. "
    "Use your read-only Jira and email tools whenever the user asks "
    "about their assigned tickets, logged worklogs, or unread emails."
)

TRIAGE_PROMPT = (
    "You are an executive assistant triaging emails and scoring job listings.\n"
    "Classify each email as 'ignore', 'reply', or 'job_lead'.\n"
    "Score each job listing from 0 to 100 against the user profile and mark "
    "'recommended=true' when it is a strong match.\n"
    "Return JSON matching EmailJobsTriageOutput."
)

WRITER_PROMPT = (
    "You are a concise, natural writing assistant drafting email replies "
    "and tailored job application cover notes on the user's behalf.\n"
    "Only draft items listed in actionable_emails and recommended_jobs.\n"
    "Do not invent facts not grounded in the user profile.\n"
    "Return JSON matching DraftActionsOutput."
)

JIRA_PLANNER_PROMPT = (
    "You are a Jira time-logging assistant proposing daily worklog entries.\n"
    "Only use issue keys present in assigned_issues.\n"
    "Propose realistic positive hour allocations summing toward remaining_hours "
    "with concise, specific comments.\n"
    "Return JSON matching JiraProposalOutput."
)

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

DEFAULT_PROMPTS: dict[str, str] = {
    "supervisor": SUPERVISOR_PROMPT,
    "direct_chat": DIRECT_CHAT_PROMPT,
    "triage": TRIAGE_PROMPT,
    "writer": WRITER_PROMPT,
    "jira_planner": JIRA_PLANNER_PROMPT,
    "job_watch": JOB_WATCH_PROMPT,
}


@dataclass(frozen=True)
class AgentSpec:
    """Declarative metadata for a logical agent shown in the Agents UI."""

    id: str
    name: str
    description: str
    model_roles: tuple[str, ...]
    prompt_keys: tuple[str, ...]
    tool_domains: tuple[str, ...] = ()
    hitl_gated: bool = False


AGENT_SPECS: tuple[AgentSpec, ...] = (
    AgentSpec(
        id="supervisor",
        name="Supervisor Router",
        description="Classifies incoming messages and routes them to a subgraph or direct chat.",
        model_roles=("supervisor",),
        prompt_keys=("supervisor",),
    ),
    AgentSpec(
        id="direct_chat",
        name="Direct Chat",
        description="Answers questions and runs read-only lookups via bound tools.",
        model_roles=("chat",),
        prompt_keys=("direct_chat",),
        tool_domains=("email", "jira"),
    ),
    AgentSpec(
        id="email_jobs",
        name="Email & Jobs",
        description="Triages unread emails, scores job listings, and drafts replies for approval.",
        model_roles=("triage", "writer"),
        prompt_keys=("triage", "writer"),
        hitl_gated=True,
    ),
    AgentSpec(
        id="email_job_watch",
        name="Job Opportunity Watcher",
        description="Checks unread emails 3x/day and alerts only when a job opportunity arrives.",
        model_roles=("triage",),
        prompt_keys=("job_watch",),
        tool_domains=("email",),
    ),
    AgentSpec(
        id="jira_hours",
        name="Jira Hours",
        description="Proposes daily worklogs, validates guardrails, and pauses for approval.",
        model_roles=("jira_planner",),
        prompt_keys=("jira_planner",),
        hitl_gated=True,
    ),
)

AGENT_SPECS_BY_ID: dict[str, AgentSpec] = {spec.id: spec for spec in AGENT_SPECS}


def resolve_prompt(
    prompt_key: str,
    overrides: dict[str, str] | None = None,
) -> str:
    """Return the active prompt for `prompt_key`, falling back to its default."""
    if overrides:
        custom = overrides.get(prompt_key)
        if isinstance(custom, str) and custom.strip():
            return custom.strip()
    return DEFAULT_PROMPTS[prompt_key]


def describe_tools(
    spec: AgentSpec,
    *,
    email_client: Any,
    jira_client: Any,
) -> list[dict[str, str]]:
    """Inspect real `@tool` definitions bound to an agent without hardcoding copies."""
    tools_out: list[dict[str, str]] = []
    for domain in spec.tool_domains:
        built = (
            build_email_tools(email_client)
            if domain == "email"
            else build_jira_tools(jira_client)
            if domain == "jira"
            else []
        )
        for tool_obj in built:
            tools_out.append(
                {
                    "name": tool_obj.name,
                    "description": (tool_obj.description or "").strip(),
                    "access": "read-only",
                }
            )
    return tools_out

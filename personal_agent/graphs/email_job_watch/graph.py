"""Graph wiring for the Email Job Opportunity Watcher subgraph.

LangGraph concepts taught in this module:
- **Subgraph wiring vs node logic**: Separating `StateGraph` assembly into one
  short file lets you read the entire watcher flow on a single screen.
- **Conditional Edges**: Short-circuiting directly to `END` when no new job
  opportunities are found so scheduled runs stay quiet.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial

from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.graph import END, START, StateGraph

from personal_agent.config.models import get_llm
from personal_agent.config.settings import Settings, get_settings
from personal_agent.graphs.email_job_watch.nodes import (
    EmailJobWatchDeps,
    classify_opportunities,
    fetch_emails,
    filter_seen,
    format_notification,
    route_after_classify,
)
from personal_agent.integrations.base import EmailClient
from personal_agent.integrations.imap_email import build_default_email_client
from personal_agent.state import EmailJobWatchState


def build_email_job_watch_graph(
    *,
    email_client: EmailClient | None = None,
    llm_factory: Callable[[str], BaseChatModel] | None = None,
    settings: Settings | None = None,
):
    """Build and compile the read-only Email Job Opportunity Watcher graph."""
    active_settings = settings or get_settings()
    resolve_llm = llm_factory or (lambda role: get_llm(role, settings=active_settings))
    deps = EmailJobWatchDeps(
        email_client=email_client or build_default_email_client(active_settings),
        resolve_llm=resolve_llm,
        settings=active_settings,
    )

    builder = StateGraph(EmailJobWatchState)
    builder.add_node("fetch_emails", partial(fetch_emails, deps=deps))
    builder.add_node("filter_seen", partial(filter_seen, deps=deps))
    builder.add_node("classify_opportunities", partial(classify_opportunities, deps=deps))
    builder.add_node("format_notification", format_notification)

    builder.add_edge(START, "fetch_emails")
    builder.add_edge("fetch_emails", "filter_seen")
    builder.add_edge("filter_seen", "classify_opportunities")
    builder.add_conditional_edges(
        "classify_opportunities",
        route_after_classify,
        {"format_notification": "format_notification", "__end__": END},
    )
    builder.add_edge("format_notification", END)

    return builder.compile()

"""Graph wiring for the Email Triage & Job Applications subgraph.

LangGraph concepts taught in this module:
- **Subgraph wiring vs node logic**: Separating `StateGraph` assembly into its
  own short file lets you read the entire workflow on a single screen.
- **Conditional Edges**: Dynamically branching to `draft_actions` only when
  actionable emails or recommended jobs exist; otherwise ending early.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.graph import END, START, StateGraph

from personal_agent.config.models import get_llm
from personal_agent.config.settings import Settings, get_settings
from personal_agent.graphs.email_jobs.nodes import (
    EmailJobsDeps,
    draft_actions,
    execute_actions,
    fetch_items,
    human_review,
    route_after_triage,
    triage_and_score,
)
from personal_agent.integrations.base import EmailClient, JobsClient
from personal_agent.state import EmailJobsState


def build_email_jobs_graph(
    *,
    email_client: EmailClient,
    jobs_client: JobsClient,
    llm_factory: Callable[[str], BaseChatModel] | None = None,
    settings: Settings | None = None,
    checkpointer: Any | None = None,
    model_overrides_provider: Callable[[], dict[str, Any]] | None = None,
    prompt_overrides_provider: Callable[[], dict[str, str]] | None = None,
):
    """Build and compile the Email & Jobs subgraph."""
    active_settings = settings or get_settings()
    resolve_llm = llm_factory or (lambda role: get_llm(role, settings=active_settings))
    deps = EmailJobsDeps(
        email_client=email_client,
        jobs_client=jobs_client,
        resolve_llm=resolve_llm,
        settings=active_settings,
        model_overrides_provider=model_overrides_provider,
        prompt_overrides_provider=prompt_overrides_provider,
    )

    builder = StateGraph(EmailJobsState)
    builder.add_node("fetch_items", partial(fetch_items, deps=deps))
    builder.add_node("triage_and_score", partial(triage_and_score, deps=deps))
    builder.add_node("draft_actions", partial(draft_actions, deps=deps))
    builder.add_node("human_review", human_review)
    builder.add_node("execute_actions", partial(execute_actions, deps=deps))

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

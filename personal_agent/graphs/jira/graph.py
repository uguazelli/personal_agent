"""Graph wiring for the Jira Daily Worklog subgraph.

LangGraph concepts taught in this module:
- **Subgraph wiring vs node logic**: Separating `StateGraph` assembly into its
  own short file keeps the full pipeline visible at a glance.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.graph import END, START, StateGraph

from personal_agent.config.models import get_llm
from personal_agent.config.settings import Settings, get_settings
from personal_agent.graphs.jira.nodes import (
    JiraDeps,
    fetch_jira_context,
    human_review,
    propose_worklogs,
    submit_worklogs,
    validate_proposal,
)
from personal_agent.integrations.base import JiraClient
from personal_agent.state import JiraState


def build_jira_graph(
    *,
    jira_client: JiraClient,
    llm_factory: Callable[[str], BaseChatModel] | None = None,
    settings: Settings | None = None,
    checkpointer: Any | None = None,
    model_overrides_provider: Callable[[], dict[str, Any]] | None = None,
    prompt_overrides_provider: Callable[[], dict[str, str]] | None = None,
):
    """Build and compile the Jira Daily Worklog subgraph."""
    active_settings = settings or get_settings()
    resolve_llm = llm_factory or (lambda role: get_llm(role, settings=active_settings))
    deps = JiraDeps(
        jira_client=jira_client,
        resolve_llm=resolve_llm,
        settings=active_settings,
        model_overrides_provider=model_overrides_provider,
        prompt_overrides_provider=prompt_overrides_provider,
    )

    builder = StateGraph(JiraState)
    builder.add_node("fetch_jira_context", partial(fetch_jira_context, deps=deps))
    builder.add_node("propose_worklogs", partial(propose_worklogs, deps=deps))
    builder.add_node("validate_proposal", validate_proposal)
    builder.add_node("human_review", partial(human_review, deps=deps))
    builder.add_node("submit_worklogs", partial(submit_worklogs, deps=deps))

    builder.add_edge(START, "fetch_jira_context")
    builder.add_edge("fetch_jira_context", "propose_worklogs")
    builder.add_edge("propose_worklogs", "validate_proposal")
    builder.add_edge("validate_proposal", "human_review")
    builder.add_edge("human_review", "submit_worklogs")
    builder.add_edge("submit_worklogs", END)

    return builder.compile(checkpointer=checkpointer)

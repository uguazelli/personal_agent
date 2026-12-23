"""Top-level supervisor graph routing requests to subgraphs or direct chat.

LangGraph concepts taught in this module:
- **Supervisor / Router Pattern**: A lightweight node (`classify_intent`)
  decides which specialized workflow handles the user request:
  `email_jobs`, `jira_hours`, or `direct_chat`.
- **Subgraph Composition**: Compiled subgraphs are attached directly as nodes
  (`builder.add_node("email_jobs", email_jobs_graph)`). LangGraph automatically
  propagates checkpointing and `interrupt()` namespaces down into the active
  subgraph, so `Command(resume=...)` resumes at the exact paused step.
- **Checkpointing**: Passing an `AsyncSqliteSaver` checkpointer to `compile()`
  persists every super-step to SQLite so paused runs survive server restarts.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from personal_agent.config.models import get_llm, invoke_structured, safe_model_label
from personal_agent.config.settings import Settings, get_settings
from personal_agent.graphs.email_jobs import build_email_jobs_graph
from personal_agent.graphs.jira import build_jira_graph
from personal_agent.integrations.base import EmailClient, JiraClient, JobsClient
from personal_agent.state import AgentState, make_trace_entry

IntentLiteral = Literal["email_jobs", "jira_hours", "direct_chat"]


class SupervisorRoute(BaseModel):
    """Structured routing decision emitted by the `supervisor` model role."""

    intent: IntentLiteral
    reasoning: str = ""


def build_supervisor_graph(
    *,
    email_client: EmailClient,
    jobs_client: JobsClient,
    jira_client: JiraClient,
    checkpointer: Any | None = None,
    llm_factory: Callable[[str], BaseChatModel] | None = None,
    settings: Settings | None = None,
):
    """Compile the top-level supervisor graph with embedded subgraphs."""
    active_settings = settings or get_settings()
    resolve_llm = llm_factory or (lambda role: get_llm(role, settings=active_settings))

    # Subgraphs compiled without their own checkpointer inherit the parent's
    # checkpointer and task namespace automatically when added as nodes.
    email_jobs_subgraph = build_email_jobs_graph(
        email_client=email_client,
        jobs_client=jobs_client,
        llm_factory=resolve_llm,
        settings=active_settings,
    )
    jira_subgraph = build_jira_graph(
        jira_client=jira_client,
        llm_factory=resolve_llm,
        settings=active_settings,
    )

    async def classify_intent(state: AgentState) -> dict[str, Any]:
        """Route via forced_intent (scheduler) or the supervisor LLM role."""
        forced = state.get("forced_intent")
        if forced in ("email_jobs", "jira_hours", "direct_chat"):
            return {
                "intent": forced,
                "trace": [
                    make_trace_entry(
                        "classify_intent",
                        f"Forced intent '{forced}' from source "
                        f"'{state.get('source', 'scheduler')}'.",
                    )
                ],
            }

        model_label = safe_model_label("supervisor", active_settings.models_config_path)
        llm = resolve_llm("supervisor")
        prompt_messages = [
            SystemMessage(
                content=(
                    "You are the routing supervisor for a personal productivity assistant.\n"
                    "Choose exactly one intent for the user's latest message:\n"
                    "- 'email_jobs': checking/triaging emails, replying to messages, "
                    "reviewing or applying to jobs.\n"
                    "- 'jira_hours': checking Jira tickets, logging daily hours, "
                    "drafting worklogs.\n"
                    "- 'direct_chat': general questions, greetings, or anything else.\n"
                    "Return JSON matching SupervisorRoute."
                )
            ),
            *(state.get("messages") or []),
        ]
        route = await invoke_structured(llm, SupervisorRoute, prompt_messages)
        summary = f"Routed request to '{route.intent}'."
        if route.reasoning:
            summary = f"{summary} ({route.reasoning})"
        return {
            "intent": route.intent,
            "trace": [make_trace_entry("classify_intent", summary, model=model_label)],
        }

    def route_by_intent(state: AgentState) -> IntentLiteral:
        """Conditional edge mapping state['intent'] to the next node."""
        intent = state.get("intent")
        if intent == "email_jobs":
            return "email_jobs"
        if intent == "jira_hours":
            return "jira_hours"
        return "direct_chat"

    async def direct_chat(state: AgentState) -> dict[str, Any]:
        """Handle general questions directly using the `chat` model role."""
        model_label = safe_model_label("chat", active_settings.models_config_path)
        llm = resolve_llm("chat")
        prompt_messages = [
            SystemMessage(content="You are a concise, helpful personal assistant."),
            *(state.get("messages") or []),
        ]
        response = await llm.ainvoke(prompt_messages)
        content = getattr(response, "content", response)
        text = content if isinstance(content, str) else str(content)
        return {
            "assistant_message": text,
            "messages": [AIMessage(content=text)],
            "trace": [
                make_trace_entry(
                    "direct_chat",
                    "Responded directly without launching a workflow.",
                    model=model_label,
                )
            ],
        }

    builder = StateGraph(AgentState)
    builder.add_node("classify_intent", classify_intent)
    builder.add_node("email_jobs", email_jobs_subgraph)
    builder.add_node("jira_hours", jira_subgraph)
    builder.add_node("direct_chat", direct_chat)

    builder.add_edge(START, "classify_intent")
    builder.add_conditional_edges(
        "classify_intent",
        route_by_intent,
        {
            "email_jobs": "email_jobs",
            "jira_hours": "jira_hours",
            "direct_chat": "direct_chat",
        },
    )
    builder.add_edge("email_jobs", END)
    builder.add_edge("jira_hours", END)
    builder.add_edge("direct_chat", END)

    return builder.compile(checkpointer=checkpointer)

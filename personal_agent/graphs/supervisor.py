"""Top-level supervisor graph routing requests to subgraphs or tool-enabled chat.

LangGraph concepts taught in this module:
- **Supervisor / Router Pattern**: A lightweight node (`classify_intent`)
  decides which specialized workflow handles the user request:
  `email_jobs`, `jira_hours`, or `direct_chat`.
- **Subgraph Composition**: Compiled subgraphs are attached directly as nodes
  (`builder.add_node("email_jobs", email_jobs_graph)`). LangGraph automatically
  propagates checkpointing and `interrupt()` namespaces down into the active
  subgraph, so `Command(resume=...)` resumes at the exact paused step.
- **ReAct Tool-Calling Loop (`ToolNode` + `tools_condition`)**: `direct_chat`
  binds read-only email & Jira tools via `llm.bind_tools(tools)`. When the LLM
  emits tool calls, `tools_condition` routes to `direct_chat_tools` (`ToolNode`)
  and loops back to `direct_chat` with the tool results.
- **Checkpointing**: Passing an `AsyncSqliteSaver` checkpointer to `compile()`
  persists every super-step to SQLite so paused runs survive server restarts.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from pydantic import BaseModel

from personal_agent.agents_registry import resolve_prompt
from personal_agent.config.models import get_llm, invoke_structured, safe_model_label
from personal_agent.config.settings import Settings, get_settings
from personal_agent.graphs.email_job_watch import build_email_job_watch_graph
from personal_agent.graphs.email_jobs import build_email_jobs_graph
from personal_agent.graphs.jira import build_jira_graph
from personal_agent.integrations.base import EmailClient, JiraClient, JobsClient
from personal_agent.state import AgentState, make_trace_entry
from personal_agent.tools import build_email_tools, build_jira_tools

IntentLiteral = Literal["email_jobs", "email_job_watch", "jira_hours", "direct_chat"]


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
    is_email_seen: Callable[[str], bool] | None = None,
    mark_emails_seen: Callable[[list[str]], None] | None = None,
    model_overrides_provider: Callable[[], dict[str, Any]] | None = None,
    prompt_overrides_provider: Callable[[], dict[str, str]] | None = None,
):
    """Compile the top-level supervisor graph with embedded subgraphs and tools."""
    active_settings = settings or get_settings()
    resolve_llm = llm_factory or (lambda role: get_llm(role, settings=active_settings))

    # Subgraphs compiled without their own checkpointer inherit the parent's
    # checkpointer and task namespace automatically when added as nodes.
    email_jobs_subgraph = build_email_jobs_graph(
        email_client=email_client,
        jobs_client=jobs_client,
        llm_factory=resolve_llm,
        settings=active_settings,
        model_overrides_provider=model_overrides_provider,
        prompt_overrides_provider=prompt_overrides_provider,
    )
    email_job_watch_subgraph = build_email_job_watch_graph(
        email_client=email_client,
        llm_factory=resolve_llm,
        settings=active_settings,
        is_seen=is_email_seen,
        mark_seen=mark_emails_seen,
        model_overrides_provider=model_overrides_provider,
        prompt_overrides_provider=prompt_overrides_provider,
    )
    jira_subgraph = build_jira_graph(
        jira_client=jira_client,
        llm_factory=resolve_llm,
        settings=active_settings,
        model_overrides_provider=model_overrides_provider,
        prompt_overrides_provider=prompt_overrides_provider,
    )

    # Read-only tools bound to direct_chat (all writes remain behind HITL interrupt).
    chat_tools = [
        *build_email_tools(email_client),
        *build_jira_tools(jira_client),
    ]

    async def classify_intent(state: AgentState) -> dict[str, Any]:
        """Route via forced_intent (scheduler) or the supervisor LLM role."""
        forced = state.get("forced_intent")
        if forced in ("email_jobs", "email_job_watch", "jira_hours", "direct_chat"):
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

        model_overrides = model_overrides_provider() if model_overrides_provider else None
        prompt_overrides = prompt_overrides_provider() if prompt_overrides_provider else None
        model_label = safe_model_label(
            "supervisor",
            active_settings.models_config_path,
            overrides=model_overrides,
        )
        llm = resolve_llm("supervisor")
        prompt_messages = [
            SystemMessage(content=resolve_prompt("supervisor", prompt_overrides)),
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
        if intent == "email_job_watch":
            return "email_job_watch"
        if intent == "jira_hours":
            return "jira_hours"
        return "direct_chat"

    async def direct_chat(state: AgentState) -> dict[str, Any]:
        """Handle direct chat and read-only lookups using bound tools."""
        model_overrides = model_overrides_provider() if model_overrides_provider else None
        prompt_overrides = prompt_overrides_provider() if prompt_overrides_provider else None
        model_label = safe_model_label(
            "chat",
            active_settings.models_config_path,
            overrides=model_overrides,
        )
        llm = resolve_llm("chat")
        try:
            chat_llm = llm.bind_tools(chat_tools)
        except (AttributeError, NotImplementedError):
            chat_llm = llm

        prompt_messages = [
            SystemMessage(content=resolve_prompt("direct_chat", prompt_overrides)),
            *(state.get("messages") or []),
        ]
        response = await chat_llm.ainvoke(prompt_messages)

        if isinstance(response, AIMessage):
            ai_msg = response
            text = ai_msg.content if isinstance(ai_msg.content, str) else str(ai_msg.content)
        else:
            content = getattr(response, "content", response)
            text = content if isinstance(content, str) else str(content)
            ai_msg = AIMessage(content=text)

        tool_calls = getattr(ai_msg, "tool_calls", None) or []
        if tool_calls:
            names = ", ".join(tc.get("name", "tool") for tc in tool_calls)
            summary = f"Requested read-only tool call(s): {names}."
        else:
            summary = "Responded directly without launching a workflow."

        return {
            "assistant_message": text,
            "messages": [ai_msg],
            "trace": [make_trace_entry("direct_chat", summary, model=model_label)],
        }

    builder = StateGraph(AgentState)
    builder.add_node("classify_intent", classify_intent)
    builder.add_node("email_jobs", email_jobs_subgraph)
    builder.add_node("email_job_watch", email_job_watch_subgraph)
    builder.add_node("jira_hours", jira_subgraph)
    builder.add_node("direct_chat", direct_chat)
    builder.add_node("direct_chat_tools", ToolNode(chat_tools))

    builder.add_edge(START, "classify_intent")
    builder.add_conditional_edges(
        "classify_intent",
        route_by_intent,
        {
            "email_jobs": "email_jobs",
            "email_job_watch": "email_job_watch",
            "jira_hours": "jira_hours",
            "direct_chat": "direct_chat",
        },
    )
    builder.add_conditional_edges(
        "direct_chat",
        tools_condition,
        {"tools": "direct_chat_tools", "__end__": END},
    )
    builder.add_edge("direct_chat_tools", "direct_chat")
    builder.add_edge("email_jobs", END)
    builder.add_edge("email_job_watch", END)
    builder.add_edge("jira_hours", END)

    return builder.compile(checkpointer=checkpointer)

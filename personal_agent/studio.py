"""Entrypoint exposing compiled graphs to LangGraph Studio & Agent Chat UI.

LangGraph concepts taught in this module:
- **Platform-Managed Checkpointing**: When served via `langgraph dev`, the
  LangGraph server supplies its own persistence and interrupt runtime, so
  exported graphs must be compiled *without* a custom checkpointer.
- **Multi-Graph Exports**: `langgraph.json` can expose both the top-level
  supervisor and individual subgraphs for focused step-by-step debugging.
"""

from __future__ import annotations

from langchain_core.language_models.chat_models import BaseChatModel

from personal_agent.config.models import get_llm
from personal_agent.config.runtime import RuntimeConfigStore
from personal_agent.config.settings import get_settings
from personal_agent.graphs.email_job_watch import build_email_job_watch_graph
from personal_agent.graphs.email_jobs import build_email_jobs_graph
from personal_agent.graphs.jira import build_jira_graph
from personal_agent.graphs.supervisor import build_supervisor_graph
from personal_agent.integrations.imap_email import build_default_email_client
from personal_agent.integrations.unconfigured import (
    UnconfiguredJiraClient,
    UnconfiguredJobsClient,
)

_settings = get_settings()
_runtime_store = RuntimeConfigStore(_settings.runtime_config_path)
_email_client = build_default_email_client(_settings)
_jobs_client = UnconfiguredJobsClient()
_jira_client = UnconfiguredJiraClient()


def _resolve_llm(role: str) -> BaseChatModel:
    eff_settings = _runtime_store.effective_settings(_settings)
    eff_cfg = _runtime_store.resolve(_settings)
    return get_llm(
        role,
        settings=eff_settings,
        overrides=eff_cfg.model_overrides or None,
    )


def _model_overrides():
    return _runtime_store.resolve(_settings).model_overrides


def _prompt_overrides():
    return _runtime_store.resolve(_settings).prompt_overrides


graph = build_supervisor_graph(
    email_client=_email_client,
    jobs_client=_jobs_client,
    jira_client=_jira_client,
    checkpointer=None,
    llm_factory=_resolve_llm,
    settings=_settings,
    model_overrides_provider=_model_overrides,
    prompt_overrides_provider=_prompt_overrides,
)

email_jobs_graph = build_email_jobs_graph(
    email_client=_email_client,
    jobs_client=_jobs_client,
    checkpointer=None,
    llm_factory=_resolve_llm,
    settings=_settings,
    model_overrides_provider=_model_overrides,
    prompt_overrides_provider=_prompt_overrides,
)

email_job_watch_graph = build_email_job_watch_graph(
    email_client=_email_client,
    checkpointer=None,
    llm_factory=_resolve_llm,
    settings=_settings,
    model_overrides_provider=_model_overrides,
    prompt_overrides_provider=_prompt_overrides,
)

jira_graph = build_jira_graph(
    jira_client=_jira_client,
    checkpointer=None,
    llm_factory=_resolve_llm,
    settings=_settings,
    model_overrides_provider=_model_overrides,
    prompt_overrides_provider=_prompt_overrides,
)

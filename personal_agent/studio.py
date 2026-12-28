"""Entrypoint exposing the Email Job Watch graph to LangGraph Studio.

LangGraph concepts taught in this module:
- **Platform-Managed Checkpointing**: When served via `langgraph dev`, the
  LangGraph server supplies its own persistence runtime, so exported graphs
  must be compiled *without* a custom checkpointer.
"""

from __future__ import annotations

from langchain_core.language_models.chat_models import BaseChatModel

from personal_agent.config.models import get_llm
from personal_agent.config.runtime import RuntimeConfigStore
from personal_agent.config.settings import get_settings
from personal_agent.graphs.email_job_watch import build_email_job_watch_graph
from personal_agent.integrations.imap_email import build_default_email_client

_settings = get_settings()
_runtime_store = RuntimeConfigStore(_settings.runtime_config_path)
_email_client = build_default_email_client(_settings)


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


email_job_watch_graph = build_email_job_watch_graph(
    email_client=_email_client,
    checkpointer=None,
    llm_factory=_resolve_llm,
    settings=_settings,
    model_overrides_provider=_model_overrides,
    prompt_overrides_provider=_prompt_overrides,
)

"""Entrypoint exposing the Email Job Watch graph to LangGraph Studio.

LangGraph concepts taught in this module:
- **Platform-Managed Checkpointing**: When served via `langgraph dev`, the
  LangGraph server supplies its own persistence runtime, so exported graphs
  must be compiled *without* a custom checkpointer.
"""

from __future__ import annotations

from personal_agent.config.settings import get_settings
from personal_agent.graphs.email_job_watch import build_email_job_watch_graph
from personal_agent.integrations.imap_email import build_default_email_client

_settings = get_settings()
email_job_watch_graph = build_email_job_watch_graph(
    email_client=build_default_email_client(_settings),
    checkpointer=None,
    settings=_settings,
)

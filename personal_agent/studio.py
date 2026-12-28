"""Entrypoint exposing the Email Job Watch graph to LangGraph Studio.

LangGraph concepts taught in this module:
- **Platform-Managed Execution**: When served via `langgraph dev`, the
  LangGraph server supplies its own runtime, so exported graphs compile
  without a custom checkpointer.
"""

from __future__ import annotations

from personal_agent.graphs.email_job_watch import build_email_job_watch_graph

email_job_watch_graph = build_email_job_watch_graph()

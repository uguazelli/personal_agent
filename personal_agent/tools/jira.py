"""Reusable read-only Jira tools for LLM tool-calling agents.

LangGraph concepts taught in this module:
- **Tool Factory Pattern**: Inject a `JiraClient` (mock in tests, real Jira
  Cloud adapter in production) into `build_jira_tools()` instead of relying on
  global singletons.
- **Read-Only Safety**: Exposes only safe inspection tools to open-ended chat
  agents; worklog writes stay gated by validation guardrails + HITL `interrupt()`.
"""

from __future__ import annotations

from typing import Any

from langchain_core.tools import BaseTool, tool

from personal_agent.integrations.base import JiraClient


def build_jira_tools(jira_client: JiraClient) -> list[BaseTool]:
    """Build reusable read-only Jira tools backed by any `JiraClient`."""

    @tool
    def list_assigned_jira_issues() -> list[dict[str, Any]]:
        """List Jira issues currently assigned to the user (key, summary, status, story_points)."""
        return [issue.model_dump() for issue in jira_client.get_my_issues()]

    @tool
    def list_jira_worklogs_for_date(target_date: str) -> list[dict[str, Any]]:
        """List Jira worklogs already logged on a given YYYY-MM-DD date."""
        return [entry.model_dump() for entry in jira_client.get_worklogs_for_date(target_date)]

    return [list_assigned_jira_issues, list_jira_worklogs_for_date]

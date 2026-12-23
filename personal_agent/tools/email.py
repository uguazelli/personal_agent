"""Reusable read-only Email tools for LLM tool-calling agents.

LangGraph concepts taught in this module:
- **Tool Factory Pattern**: Inject an `EmailClient` (mock in tests, real Gmail
  adapter in production) into `build_email_tools()` instead of relying on global
  singletons.
- **Read-Only Safety**: Exposes only safe inspection tools to open-ended chat
  agents; external email sends stay gated by HITL `interrupt()`.
"""

from __future__ import annotations

from typing import Any

from langchain_core.tools import BaseTool, tool

from personal_agent.integrations.base import EmailClient


def build_email_tools(email_client: EmailClient) -> list[BaseTool]:
    """Build reusable read-only email tools backed by any `EmailClient`."""

    @tool
    def list_unread_emails() -> list[dict[str, Any]]:
        """List unread emails in the user's inbox (sender, subject, body, received_at)."""
        return [email.model_dump() for email in email_client.list_unread()]

    return [list_unread_emails]

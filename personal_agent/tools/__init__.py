"""Reusable LangChain `@tool` factories backed by `integrations/` Protocols.

Only capabilities that an LLM agent chooses to invoke dynamically belong here.
Deterministic post-approval writes continue calling `integrations/` clients
directly.
"""

from personal_agent.tools.email import build_email_tools
from personal_agent.tools.jira import build_jira_tools

__all__ = [
    "build_email_tools",
    "build_jira_tools",
]

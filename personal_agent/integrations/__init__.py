"""External email integration protocol and adapters."""

from personal_agent.integrations.base import EmailClient, EmailMessage
from personal_agent.integrations.imap_email import (
    ImapEmailClient,
    build_default_email_client,
)
from personal_agent.integrations.unconfigured import UnconfiguredEmailClient

__all__ = [
    "EmailClient",
    "EmailMessage",
    "ImapEmailClient",
    "UnconfiguredEmailClient",
    "build_default_email_client",
]

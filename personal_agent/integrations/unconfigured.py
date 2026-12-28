"""Default unconfigured email adapter used before IMAP credentials are set.

Satisfies the `@runtime_checkable` `EmailClient` `Protocol` from
`personal_agent.integrations.base` and returns `[]` so scheduled checks stay
quiet until a real mailbox is configured.
"""

from __future__ import annotations

from personal_agent.integrations.base import EmailMessage


class UnconfiguredEmailClient:
    """No-op `EmailClient` used until IMAP credentials are configured."""

    def list_unread(self) -> list[EmailMessage]:
        return []

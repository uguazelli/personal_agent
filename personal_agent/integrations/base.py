"""Domain models and Protocols defining the read-only email adapter.

LangGraph nodes depend only on the `EmailClient` Protocol. Real IMAP or API
adapters plug in behind this contract without touching graph logic, while
`tests/fakes.py` supplies an in-memory double for offline tests.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from pydantic import BaseModel


class EmailMessage(BaseModel):
    """Represents an incoming email message."""

    id: str
    sender: str
    subject: str
    body: str
    received_at: str
    is_read: bool = False


@runtime_checkable
class EmailClient(Protocol):
    """Read-only adapter contract for fetching recent emails."""

    def list_unread(self) -> list[EmailMessage]: ...

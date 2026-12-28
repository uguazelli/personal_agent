"""In-memory fake read-only email client strictly for deterministic pytest runs."""

from __future__ import annotations

from personal_agent.integrations.base import EmailMessage


def default_emails() -> list[EmailMessage]:
    return [
        EmailMessage(
            id="em-1",
            sender="recruiter@acme.example",
            subject="Senior Python & LangGraph Role",
            body="We noticed your background with LangGraph and Python.",
            received_at="2026-12-23T09:00:00+00:00",
        ),
        EmailMessage(
            id="em-2",
            sender="digest@news.example",
            subject="Weekly Tech Digest",
            body="Here are this week's top links.",
            received_at="2026-12-23T08:00:00+00:00",
        ),
    ]


class FakeEmailClient:
    """In-memory read-only `EmailClient` double for tests."""

    def __init__(self, emails: list[EmailMessage] | None = None) -> None:
        self.emails: list[EmailMessage] = (
            list(emails) if emails is not None else default_emails()
        )

    def list_unread(self) -> list[EmailMessage]:
        return [e for e in self.emails if not e.is_read]

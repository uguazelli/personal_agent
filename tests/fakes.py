"""In-memory fake doubles strictly for deterministic pytest runs."""

from __future__ import annotations

from typing import Any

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

    def list_recent(self) -> list[EmailMessage]:
        return list(self.emails)


class _FakeStructuredRunner:
    def __init__(self, parent: FakeStructuredLLM, schema: type[Any]) -> None:
        self._parent = parent
        self._schema = schema

    async def ainvoke(self, _messages: Any) -> Any:
        self._parent.calls += 1
        return self._schema.model_validate(self._parent.payload)


class FakeStructuredLLM:
    """Stub LLM implementing `.with_structured_output(schema).ainvoke(...)`."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.calls = 0

    def with_structured_output(self, schema: type[Any]) -> _FakeStructuredRunner:
        return _FakeStructuredRunner(self, schema)

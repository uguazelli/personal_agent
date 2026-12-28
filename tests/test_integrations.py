"""Protocol conformance tests for read-only email adapters."""

from __future__ import annotations

from personal_agent.integrations import (
    EmailClient,
    ImapEmailClient,
    UnconfiguredEmailClient,
)
from tests.fakes import FakeEmailClient


def test_email_clients_implement_protocol() -> None:
    unconfigured = UnconfiguredEmailClient()
    imap_client = ImapEmailClient(
        host="imap.example.com",
        username="me@example.com",
        password="secret",
    )
    fake = FakeEmailClient()

    assert isinstance(unconfigured, EmailClient)
    assert isinstance(imap_client, EmailClient)
    assert isinstance(fake, EmailClient)

    assert unconfigured.list_recent() == []
    assert len(fake.list_recent()) == 2

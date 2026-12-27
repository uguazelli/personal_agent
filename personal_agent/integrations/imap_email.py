"""Read-only IMAP email adapter implementing the `EmailClient` Protocol.

Uses Python's standard library (`imaplib` and `email`) so no extra dependencies
are required. Works with Gmail (using an App Password), Fastmail, iCloud,
Outlook, and any standard IMAP-over-SSL server.
"""

from __future__ import annotations

import email
import html
import imaplib
import logging
import re
from datetime import UTC, datetime, timedelta
from email.header import decode_header, make_header
from email.message import Message
from email.utils import parsedate_to_datetime
from typing import Any

from personal_agent.config.settings import Settings
from personal_agent.integrations.base import EmailClient, EmailDraft, EmailMessage
from personal_agent.integrations.unconfigured import (
    IntegrationNotConfiguredError,
    UnconfiguredEmailClient,
)

logger = logging.getLogger(__name__)

MAX_BODY_CHARS = 4000
MAX_FETCH_MESSAGES = 50


class ImapEmailClient:
    """Read-only IMAP-over-SSL implementation of `EmailClient`."""

    def __init__(
        self,
        *,
        host: str,
        port: int = 993,
        username: str,
        password: str,
        mailbox: str = "INBOX",
        lookback_days: int = 2,
        timeout: float = 30.0,
    ) -> None:
        self.host = host.strip()
        self.port = int(port)
        self.username = username.strip()
        self.password = password
        self.mailbox = mailbox.strip() or "INBOX"
        self.lookback_days = max(1, int(lookback_days))
        self.timeout = timeout

    def list_unread(self) -> list[EmailMessage]:
        """Connect read-only and fetch recent emails (read + unread) within lookback_days.

        Deduplication is handled downstream by SQLite (`notified_emails`), so
        scanning both read and unread recent messages prevents missing job leads
        that you already opened on your phone before the scheduled check runs.
        """
        since_date = (datetime.now(UTC) - timedelta(days=self.lookback_days)).strftime(
            "%d-%b-%Y"
        )
        messages: list[EmailMessage] = []
        with imaplib.IMAP4_SSL(self.host, self.port, timeout=self.timeout) as conn:
            conn.login(self.username, self.password)
            status, _ = conn.select(self.mailbox, readonly=True)
            if status != "OK":
                logger.warning("IMAP select failed for mailbox %r: %s", self.mailbox, status)
                return []

            status, data = conn.uid("search", None, "SINCE", since_date)
            if status != "OK" or not data or not data[0]:
                return []

            uids = data[0].split()
            # Keep the most recent messages to bound latency and LLM cost.
            for uid_bytes in uids[-MAX_FETCH_MESSAGES:]:
                uid_str = uid_bytes.decode("ascii", errors="ignore").strip()
                fetch_status, msg_data = conn.uid("fetch", uid_str, "(FLAGS BODY.PEEK[])")
                if fetch_status != "OK" or not msg_data:
                    continue
                raw_bytes = _extract_raw_message_bytes(msg_data)
                if raw_bytes is None:
                    continue
                is_read = _extract_seen_flag(msg_data)
                parsed = _parse_mime_message(
                    raw_bytes,
                    fallback_id=f"imap-{uid_str}",
                    is_read=is_read,
                )
                messages.append(parsed)

        return messages

    def create_draft(self, draft: EmailDraft) -> dict[str, Any]:
        raise IntegrationNotConfiguredError(
            "IMAP adapter is read-only; creating drafts is not enabled "
            f"(target: {draft.to})."
        )

    def send_email(self, draft: EmailDraft) -> dict[str, Any]:
        raise IntegrationNotConfiguredError(
            "IMAP adapter is read-only; sending emails is not enabled "
            f"(target: {draft.to})."
        )


def build_default_email_client(settings: Settings) -> EmailClient:
    """Return `ImapEmailClient` when IMAP settings are complete, else unconfigured."""
    if settings.imap_host and settings.imap_username and settings.imap_password:
        return ImapEmailClient(
            host=settings.imap_host,
            port=settings.imap_port,
            username=settings.imap_username,
            password=settings.imap_password,
            mailbox=settings.imap_mailbox,
            lookback_days=settings.imap_lookback_days,
        )
    return UnconfiguredEmailClient()


def _extract_raw_message_bytes(msg_data: list[Any]) -> bytes | None:
    """Extract the raw RFC 822 payload bytes from an `imaplib` fetch response."""
    for part in msg_data:
        if isinstance(part, tuple) and len(part) >= 2 and isinstance(part[1], (bytes, bytearray)):
            return bytes(part[1])
    return None


def _extract_seen_flag(msg_data: list[Any]) -> bool:
    """Return True if the IMAP FETCH response header includes the `\\Seen` flag."""
    for part in msg_data:
        if isinstance(part, tuple) and part and isinstance(part[0], (bytes, bytearray)):
            if b"\\Seen" in part[0]:
                return True
    return False


def _decode_header_value(raw: str | None) -> str:
    if not raw:
        return ""
    try:
        return str(make_header(decode_header(raw))).strip()
    except Exception:
        return raw.strip()


def _strip_html(text: str) -> str:
    without_scripts = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", text)
    without_tags = re.sub(r"(?s)<[^>]+>", " ", without_scripts)
    unescaped = html.unescape(without_tags)
    return re.sub(r"\s+", " ", unescaped).strip()


def _extract_body(msg: Message) -> str:
    """Prefer `text/plain`; fall back to tag-stripped `text/html`."""
    plain_parts: list[str] = []
    html_parts: list[str] = []

    if msg.is_multipart():
        for part in msg.walk():
            disposition = str(part.get("Content-Disposition") or "").lower()
            if "attachment" in disposition:
                continue
            content_type = part.get_content_type()
            payload = part.get_payload(decode=True)
            if not isinstance(payload, (bytes, bytearray)):
                continue
            charset = part.get_content_charset() or "utf-8"
            decoded = payload.decode(charset, errors="replace")
            if content_type == "text/plain":
                plain_parts.append(decoded)
            elif content_type == "text/html":
                html_parts.append(decoded)
    else:
        payload = msg.get_payload(decode=True)
        if isinstance(payload, (bytes, bytearray)):
            charset = msg.get_content_charset() or "utf-8"
            decoded = payload.decode(charset, errors="replace")
            if msg.get_content_type() == "text/html":
                html_parts.append(decoded)
            else:
                plain_parts.append(decoded)

    body = "\n".join(plain_parts).strip()
    if not body and html_parts:
        body = _strip_html("\n".join(html_parts))
    return body[:MAX_BODY_CHARS]


def _parse_mime_message(
    raw_bytes: bytes,
    *,
    fallback_id: str,
    is_read: bool = False,
) -> EmailMessage:
    """Parse raw RFC 822 email bytes into an `EmailMessage` model."""
    msg = email.message_from_bytes(raw_bytes)
    message_id = _decode_header_value(msg.get("Message-ID")) or fallback_id
    sender = _decode_header_value(msg.get("From"))
    subject = _decode_header_value(msg.get("Subject")) or "(No subject)"
    raw_date = _decode_header_value(msg.get("Date"))
    try:
        received_at = parsedate_to_datetime(raw_date).isoformat() if raw_date else ""
    except Exception:
        received_at = raw_date
    body = _extract_body(msg)
    return EmailMessage(
        id=message_id,
        sender=sender,
        subject=subject,
        body=body,
        received_at=received_at,
        is_read=is_read,
    )

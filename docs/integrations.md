# Integrations & Swapping Email Adapters

The `email_job_watch` graph communicates with email strictly through the
read-only `EmailClient` `Protocol` in `personal_agent/integrations/base.py`:

- `EmailClient.list_recent() -> list[EmailMessage]`

Two implementations ship out of the box:
- `ImapEmailClient` (`personal_agent/integrations/imap_email.py`) — read-only
  IMAP-over-SSL client built on Python stdlib (`imaplib` + `email`), enabled when
  `IMAP_HOST`, `IMAP_USERNAME`, and `IMAP_PASSWORD` are set.
- `UnconfiguredEmailClient` (`personal_agent/integrations/base.py`) —
  safe default returning `[]` when IMAP credentials are not configured.

Offline test doubles live in `tests/fakes.py` (`FakeEmailClient`).

## Swapping in Another Email Provider (e.g., Gmail API)

1. Create a new module such as `personal_agent/integrations/gmail.py`
   implementing `list_recent() -> list[EmailMessage]`.
2. Map each message's ID, sender, subject, body, and ISO-8601 timestamp into
   `EmailMessage`. Keep message IDs stable so SQLite `notified_emails`
   deduplication keeps working across runs.
3. Return your new client from `build_default_email_client(settings)` or pass it
   directly to `build_email_job_watch_graph(email_client=...)` in
   `personal_agent/api/app.py` and `personal_agent/studio.py`.
4. Add protocol-conformance and parsing tests in `tests/` using offline
   fixtures.

> **Tip:** Whenever you later add write actions (sending replies or applying to
> jobs), keep them behind a separate write protocol and gate execution with
> LangGraph `interrupt()` human approval.

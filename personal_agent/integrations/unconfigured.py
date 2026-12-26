"""Default unconfigured integration adapters used before real APIs are wired in.

Each adapter satisfies the corresponding `@runtime_checkable` `Protocol` from
`personal_agent.integrations.base`:
- Read methods return empty lists (`[]`) so chat and scheduled checks stay quiet
  until a real service client is connected.
- Write methods raise `IntegrationNotConfiguredError` so no external side effect
  can silently pretend to succeed.
"""

from __future__ import annotations

from typing import Any

from personal_agent.integrations.base import (
    EmailDraft,
    EmailMessage,
    JiraIssue,
    JiraWorklogEntry,
    JobApplicationDraft,
    JobListing,
)


class IntegrationNotConfiguredError(RuntimeError):
    """Raised when a write action targets an integration with no real adapter."""


class UnconfiguredEmailClient:
    """No-op `EmailClient` used until a real email provider is configured."""

    def list_unread(self) -> list[EmailMessage]:
        return []

    def create_draft(self, draft: EmailDraft) -> dict[str, Any]:
        raise IntegrationNotConfiguredError(
            f"Email integration is not configured (cannot draft reply to {draft.to})."
        )

    def send_email(self, draft: EmailDraft) -> dict[str, Any]:
        raise IntegrationNotConfiguredError(
            f"Email integration is not configured (cannot send email to {draft.to})."
        )


class UnconfiguredJobsClient:
    """No-op `JobsClient` used until a real job source is configured."""

    def list_matching_jobs(self) -> list[JobListing]:
        return []

    def submit_application(self, application: JobApplicationDraft) -> dict[str, Any]:
        raise IntegrationNotConfiguredError(
            "Jobs integration is not configured "
            f"(cannot apply to {application.company} - {application.title})."
        )


class UnconfiguredJiraClient:
    """No-op `JiraClient` used until a real Jira Cloud adapter is configured."""

    def get_my_issues(self) -> list[JiraIssue]:
        return []

    def log_worklog(self, entry: JiraWorklogEntry) -> dict[str, Any]:
        raise IntegrationNotConfiguredError(
            f"Jira integration is not configured (cannot log {entry.hours}h on {entry.issue_key})."
        )

    def get_worklogs_for_date(self, target_date: str) -> list[JiraWorklogEntry]:
        return []

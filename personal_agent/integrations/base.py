"""Domain models and Protocols defining external service adapters.

LangGraph nodes depend only on these Protocols (`EmailClient`, `JobsClient`,
`JiraClient`). Real Gmail, job-board, or Jira Cloud adapters plug in behind
these contracts without touching graph logic, while `tests/fakes.py` supplies
in-memory doubles for offline tests.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel


class EmailMessage(BaseModel):
    """Represents an incoming email message."""

    id: str
    sender: str
    subject: str
    body: str
    received_at: str
    is_read: bool = False


class EmailDraft(BaseModel):
    """Represents a proposed or sent reply to an email."""

    email_id: str
    to: str
    subject: str
    body: str


class JobListing(BaseModel):
    """Represents a candidate job posting."""

    id: str
    company: str
    title: str
    location: str
    description: str
    url: str
    applied: bool = False


class JobApplicationDraft(BaseModel):
    """Represents a proposed or submitted job application."""

    job_id: str
    company: str
    title: str
    cover_note: str


class JiraIssue(BaseModel):
    """Represents an assigned Jira issue."""

    key: str
    summary: str
    status: str
    story_points: float | None = None


class JiraWorklogEntry(BaseModel):
    """Represents a single daily worklog entry for a Jira issue."""

    issue_key: str
    hours: float
    comment: str
    date: str


@runtime_checkable
class EmailClient(Protocol):
    """Adapter contract for reading, drafting, and sending emails."""

    def list_unread(self) -> list[EmailMessage]: ...

    def create_draft(self, draft: EmailDraft) -> dict[str, Any]: ...

    def send_email(self, draft: EmailDraft) -> dict[str, Any]: ...


@runtime_checkable
class JobsClient(Protocol):
    """Adapter contract for discovering jobs and submitting applications."""

    def list_matching_jobs(self) -> list[JobListing]: ...

    def submit_application(self, application: JobApplicationDraft) -> dict[str, Any]: ...


@runtime_checkable
class JiraClient(Protocol):
    """Adapter contract for reading assigned Jira issues and logging time."""

    def get_my_issues(self) -> list[JiraIssue]: ...

    def log_worklog(self, entry: JiraWorklogEntry) -> dict[str, Any]: ...

    def get_worklogs_for_date(self, target_date: str) -> list[JiraWorklogEntry]: ...

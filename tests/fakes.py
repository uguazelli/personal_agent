"""In-memory fake integration clients strictly for deterministic pytest runs."""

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


def default_jobs() -> list[JobListing]:
    return [
        JobListing(
            id="job-1",
            company="Acme Labs",
            title="Senior AI Engineer",
            location="Remote",
            description="Build LangGraph agents and Python backends.",
            url="https://jobs.example/acme-ai",
        ),
    ]


def default_jira_issues() -> list[JiraIssue]:
    return [
        JiraIssue(
            key="PLAT-101",
            summary="Build supervisor graph routing",
            status="In Progress",
            story_points=5.0,
        ),
        JiraIssue(
            key="PLAT-102",
            summary="Add Jira worklog approval flow",
            status="In Progress",
            story_points=3.0,
        ),
    ]


class FakeEmailClient:
    """In-memory `EmailClient` double for tests."""

    def __init__(self, emails: list[EmailMessage] | None = None) -> None:
        self.emails: list[EmailMessage] = (
            list(emails) if emails is not None else default_emails()
        )
        self.drafts: list[EmailDraft] = []
        self.sent_emails: list[EmailDraft] = []

    def list_unread(self) -> list[EmailMessage]:
        return [e for e in self.emails if not e.is_read]

    def create_draft(self, draft: EmailDraft) -> dict[str, Any]:
        self.drafts.append(draft)
        return {"id": f"draft-{len(self.drafts)}", "to": draft.to, "status": "draft"}

    def send_email(self, draft: EmailDraft) -> dict[str, Any]:
        self.sent_emails.append(draft)
        return {"id": f"sent-{len(self.sent_emails)}", "to": draft.to, "status": "sent"}


class FakeJobsClient:
    """In-memory `JobsClient` double for tests."""

    def __init__(self, jobs: list[JobListing] | None = None) -> None:
        self.jobs: list[JobListing] = list(jobs) if jobs is not None else default_jobs()
        self.applications: list[JobApplicationDraft] = []

    def list_matching_jobs(self) -> list[JobListing]:
        return [j for j in self.jobs if not j.applied]

    def submit_application(self, application: JobApplicationDraft) -> dict[str, Any]:
        self.applications.append(application)
        for job in self.jobs:
            if job.id == application.job_id:
                job.applied = True
        return {
            "id": f"app-{len(self.applications)}",
            "job_id": application.job_id,
            "status": "submitted",
        }


class FakeJiraClient:
    """In-memory `JiraClient` double for tests."""

    def __init__(self, issues: list[JiraIssue] | None = None) -> None:
        self.issues: list[JiraIssue] = (
            list(issues) if issues is not None else default_jira_issues()
        )
        self.worklogs: list[JiraWorklogEntry] = []

    def get_my_issues(self) -> list[JiraIssue]:
        return list(self.issues)

    def log_worklog(self, entry: JiraWorklogEntry) -> dict[str, Any]:
        self.worklogs.append(entry)
        return {
            "id": f"wl-{len(self.worklogs)}",
            "issue_key": entry.issue_key,
            "hours": entry.hours,
            "date": entry.date,
            "status": "logged",
        }

    def get_worklogs_for_date(self, target_date: str) -> list[JiraWorklogEntry]:
        return [w for w in self.worklogs if w.date == target_date]


def make_fake_clients() -> tuple[FakeEmailClient, FakeJobsClient, FakeJiraClient]:
    """Return a fresh tuple of in-memory fake clients."""
    return FakeEmailClient(), FakeJobsClient(), FakeJiraClient()

"""Protocol conformance tests for default unconfigured adapters."""

from __future__ import annotations

import pytest

from personal_agent.integrations import (
    EmailClient,
    EmailDraft,
    IntegrationNotConfiguredError,
    JiraClient,
    JiraWorklogEntry,
    JobApplicationDraft,
    JobsClient,
    UnconfiguredEmailClient,
    UnconfiguredJiraClient,
    UnconfiguredJobsClient,
)
from tests.fakes import make_fake_clients


def test_unconfigured_clients_implement_protocols_and_fail_on_writes() -> None:
    email_client = UnconfiguredEmailClient()
    jobs_client = UnconfiguredJobsClient()
    jira_client = UnconfiguredJiraClient()

    assert isinstance(email_client, EmailClient)
    assert isinstance(jobs_client, JobsClient)
    assert isinstance(jira_client, JiraClient)

    assert email_client.list_unread() == []
    assert jobs_client.list_matching_jobs() == []
    assert jira_client.get_my_issues() == []
    assert jira_client.get_worklogs_for_date("2026-12-25") == []

    with pytest.raises(IntegrationNotConfiguredError):
        email_client.create_draft(
            EmailDraft(email_id="1", to="a@b.com", subject="Hi", body="Body")
        )
    with pytest.raises(IntegrationNotConfiguredError):
        email_client.send_email(
            EmailDraft(email_id="1", to="a@b.com", subject="Hi", body="Body")
        )
    with pytest.raises(IntegrationNotConfiguredError):
        jobs_client.submit_application(
            JobApplicationDraft(job_id="1", company="Acme", title="Eng", cover_note="Hi")
        )
    with pytest.raises(IntegrationNotConfiguredError):
        jira_client.log_worklog(
            JiraWorklogEntry(issue_key="PLAT-1", hours=2.0, comment="Work", date="2026-12-25")
        )


def test_fake_clients_implement_protocols() -> None:
    email_client, jobs_client, jira_client = make_fake_clients()
    assert isinstance(email_client, EmailClient)
    assert isinstance(jobs_client, JobsClient)
    assert isinstance(jira_client, JiraClient)

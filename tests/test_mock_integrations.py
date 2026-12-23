"""Tests for MockStore and mock integration clients."""

from __future__ import annotations

from pathlib import Path

from personal_agent.integrations.base import (
    EmailClient,
    EmailDraft,
    JiraClient,
    JiraWorklogEntry,
    JobsClient,
)
from personal_agent.integrations.mock import MockStore, get_mock_clients


def test_mock_store_seed_data(tmp_path: Path) -> None:
    store = MockStore(tmp_path / "mock_state.json")
    data = store.load()

    assert isinstance(data, dict)
    assert len(data["emails"]) >= 3
    assert len(data["jobs"]) >= 1
    assert len(data["jira_issues"]) >= 1
    assert "action_log" in data
    assert "worklogs" in data
    assert "sent_emails" in data
    assert "drafts" in data
    assert "applications" in data


def test_mock_clients_implement_protocols(tmp_path: Path) -> None:
    store = MockStore(tmp_path / "mock_state.json")
    email_client, jobs_client, jira_client = get_mock_clients(store)

    assert isinstance(email_client, EmailClient) or all(
        hasattr(email_client, attr) for attr in ("list_unread", "create_draft", "send_email")
    )
    assert isinstance(jobs_client, JobsClient) or all(
        hasattr(jobs_client, attr) for attr in ("list_matching_jobs", "submit_application")
    )
    assert isinstance(jira_client, JiraClient) or all(
        hasattr(jira_client, attr)
        for attr in ("get_my_issues", "log_worklog", "get_worklogs_for_date")
    )


def test_mock_email_client_crud_and_action_log(tmp_path: Path) -> None:
    store = MockStore(tmp_path / "mock_state.json")
    email_client, _, _ = get_mock_clients(store)

    unread = email_client.list_unread()
    assert len(unread) >= 1
    target = unread[0]

    draft = EmailDraft(
        email_id=target.id,
        to=target.sender,
        subject=f"Re: {target.subject}",
        body="Thanks for reaching out!",
    )
    email_client.create_draft(draft)
    after_draft = store.load()
    assert len(after_draft["drafts"]) == 1
    assert len(after_draft["action_log"]) >= 1

    email_client.send_email(draft)
    after_send = store.load()
    assert len(after_send["sent_emails"]) == 1
    assert len(after_send["action_log"]) >= 2

    remaining_unread = email_client.list_unread()
    assert all(m.id != target.id for m in remaining_unread)


def test_mock_jobs_client_crud_and_action_log(tmp_path: Path) -> None:
    store = MockStore(tmp_path / "mock_state.json")
    _, jobs_client, _ = get_mock_clients(store)

    jobs = jobs_client.list_matching_jobs()
    assert len(jobs) >= 1
    job = jobs[0]
    assert job.applied is False

    from personal_agent.integrations.base import JobApplicationDraft

    app_draft = JobApplicationDraft(
        job_id=job.id,
        company=job.company,
        title=job.title,
        cover_note="Excited to apply.",
    )
    jobs_client.submit_application(app_draft)

    state = store.load()
    assert len(state["applications"]) == 1
    assert len(state["action_log"]) >= 1
    updated_jobs = [j for j in state["jobs"] if j["id"] == job.id]
    assert updated_jobs and updated_jobs[0]["applied"] is True


def test_mock_jira_client_crud_and_action_log(tmp_path: Path) -> None:
    store = MockStore(tmp_path / "mock_state.json")
    _, _, jira_client = get_mock_clients(store)

    issues = jira_client.get_my_issues()
    assert len(issues) >= 1
    issue = issues[0]

    entry = JiraWorklogEntry(
        issue_key=issue.key,
        hours=2.5,
        comment="Implemented unit tests",
        date="2026-12-23",
    )
    jira_client.log_worklog(entry)

    day_logs = jira_client.get_worklogs_for_date("2026-12-23")
    assert len(day_logs) == 1
    assert day_logs[0].issue_key == issue.key
    assert day_logs[0].hours == 2.5

    other_day = jira_client.get_worklogs_for_date("2020-01-01")
    assert other_day == []

    state = store.load()
    assert len(state["action_log"]) >= 1


def test_mock_store_reset_restores_seed(tmp_path: Path) -> None:
    store = MockStore(tmp_path / "mock_state.json")
    email_client, _, jira_client = get_mock_clients(store)

    initial_unread = len(email_client.list_unread())
    unread_one = email_client.list_unread()[0]
    email_client.send_email(
        EmailDraft(
            email_id=unread_one.id,
            to=unread_one.sender,
            subject="Re: hi",
            body="hello",
        )
    )
    issue = jira_client.get_my_issues()[0]
    jira_client.log_worklog(
        JiraWorklogEntry(
            issue_key=issue.key,
            hours=1.0,
            comment="Work",
            date="2026-12-23",
        )
    )

    assert len(store.load()["sent_emails"]) == 1
    assert len(store.load()["worklogs"]) == 1

    fresh = store.reset()
    assert fresh["sent_emails"] == []
    assert fresh["worklogs"] == []
    assert fresh["drafts"] == []
    assert fresh["applications"] == []
    assert fresh["action_log"] == []
    assert len(email_client.list_unread()) == initial_unread

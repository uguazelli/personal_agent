"""Unit tests for reusable read-only LangChain tools."""

from __future__ import annotations

from pathlib import Path

from personal_agent.integrations.base import JiraWorklogEntry
from personal_agent.integrations.mock import MockStore, get_mock_clients
from personal_agent.tools import build_email_tools, build_jira_tools


def test_build_email_tools_lists_unread_emails(tmp_path: Path) -> None:
    store = MockStore(tmp_path / "mock_state.json")
    email_client, _, _ = get_mock_clients(store)

    tools = build_email_tools(email_client)
    tools_by_name = {t.name: t for t in tools}
    assert set(tools_by_name.keys()) == {"list_unread_emails"}

    result = tools_by_name["list_unread_emails"].invoke({})
    assert isinstance(result, list)
    assert len(result) == 4
    assert all("sender" in item and "subject" in item for item in result)


def test_build_jira_tools_lists_issues_and_worklogs(tmp_path: Path) -> None:
    store = MockStore(tmp_path / "mock_state.json")
    _, _, jira_client = get_mock_clients(store)
    jira_client.log_worklog(
        JiraWorklogEntry(
            issue_key="PLAT-101",
            hours=2.5,
            comment="Built cache layer",
            date="2026-12-23",
        )
    )

    tools = build_jira_tools(jira_client)
    tools_by_name = {t.name: t for t in tools}
    assert set(tools_by_name.keys()) == {
        "list_assigned_jira_issues",
        "list_jira_worklogs_for_date",
    }

    issues = tools_by_name["list_assigned_jira_issues"].invoke({})
    assert len(issues) == 4
    assert any(i["key"] == "PLAT-101" for i in issues)

    worklogs = tools_by_name["list_jira_worklogs_for_date"].invoke(
        {"target_date": "2026-12-23"}
    )
    assert len(worklogs) == 1
    assert worklogs[0]["issue_key"] == "PLAT-101"
    assert worklogs[0]["hours"] == 2.5

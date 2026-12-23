"""External integration protocols and mock adapters."""

from personal_agent.integrations.base import (
    EmailClient,
    EmailDraft,
    EmailMessage,
    JiraClient,
    JiraIssue,
    JiraWorklogEntry,
    JobApplicationDraft,
    JobListing,
    JobsClient,
)
from personal_agent.integrations.mock import (
    MockEmailClient,
    MockJiraClient,
    MockJobsClient,
    MockStore,
    get_mock_clients,
)

__all__ = [
    "EmailClient",
    "EmailDraft",
    "EmailMessage",
    "JiraClient",
    "JiraIssue",
    "JiraWorklogEntry",
    "JobApplicationDraft",
    "JobListing",
    "JobsClient",
    "MockEmailClient",
    "MockJiraClient",
    "MockJobsClient",
    "MockStore",
    "get_mock_clients",
]

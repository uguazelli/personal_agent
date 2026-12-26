"""External integration protocols and default unconfigured adapters."""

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
from personal_agent.integrations.unconfigured import (
    IntegrationNotConfiguredError,
    UnconfiguredEmailClient,
    UnconfiguredJiraClient,
    UnconfiguredJobsClient,
)

__all__ = [
    "EmailClient",
    "EmailDraft",
    "EmailMessage",
    "IntegrationNotConfiguredError",
    "JiraClient",
    "JiraIssue",
    "JiraWorklogEntry",
    "JobApplicationDraft",
    "JobListing",
    "JobsClient",
    "UnconfiguredEmailClient",
    "UnconfiguredJiraClient",
    "UnconfiguredJobsClient",
]

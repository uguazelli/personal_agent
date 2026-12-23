"""JSON-backed mock store and adapters for local development and testing.

Every mutating adapter method persists changes to `MockStore` and appends a
timestamped entry to `action_log` so the dashboard can show exactly what the
agent executed after human approval.
"""

from __future__ import annotations

import copy
import json
import os
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from personal_agent.config.settings import get_settings
from personal_agent.integrations.base import (
    EmailDraft,
    EmailMessage,
    JiraIssue,
    JiraWorklogEntry,
    JobApplicationDraft,
    JobListing,
)


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _default_seed_data() -> dict[str, Any]:
    """Return fresh, realistic seed data for local demos and tests."""
    return {
        "emails": [
            {
                "id": "email-1",
                "sender": "noreply@aiweekly.dev",
                "subject": "AI Weekly #142: Agentic Workflows in Production",
                "body": (
                    "Welcome to this week's digest! Read how engineering teams evaluate "
                    "multi-agent graphs, benchmark tool-calling latency, and trim prompt "
                    "tokens. Click here to unsubscribe."
                ),
                "received_at": "2026-12-23T08:15:00+00:00",
                "is_read": False,
            },
            {
                "id": "email-2",
                "sender": "maria.silva@talentbridge.io",
                "subject": "Senior AI & Python Engineer role at NovaStack (Remote)",
                "body": (
                    "Hi Alex, I came across your background in Python, FastAPI, and LangGraph. "
                    "NovaStack is hiring a Senior AI Engineer (100% remote, LATAM friendly) "
                    "to own their agent orchestration platform. Would you be open to a quick "
                    "intro call this week?"
                ),
                "received_at": "2026-12-23T09:05:00+00:00",
                "is_read": False,
            },
            {
                "id": "email-3",
                "sender": "carlos.mendes@acme-corp.internal",
                "subject": "URGENT: Checkout webhook timeouts in production",
                "body": (
                    "Hey Alex, we're seeing intermittent 504 timeouts on the checkout webhook "
                    "consumer since 08:40 UTC. Can you check whether yesterday's retry queue "
                    "deployment touched the connection pool timeout?"
                ),
                "received_at": "2026-12-23T10:12:00+00:00",
                "is_read": False,
            },
            {
                "id": "email-4",
                "sender": "ana.costa@acme-corp.internal",
                "subject": "Sprint planning: estimate check for PLAT-101",
                "body": (
                    "Quick question before standup — are we keeping PLAT-101 at 5 story points "
                    "or splitting the caching layer into a follow-up ticket?"
                ),
                "received_at": "2026-12-23T11:00:00+00:00",
                "is_read": False,
            },
        ],
        "jobs": [
            {
                "id": "job-1",
                "company": "NovaStack",
                "title": "Senior AI Engineer (Agent Platform)",
                "location": "Remote (LATAM / Americas)",
                "description": (
                    "Build production LangGraph agents, FastAPI microservices, and evaluation "
                    "pipelines in Python with PostgreSQL and AWS."
                ),
                "url": "https://jobs.example.com/novastack/senior-ai-engineer",
                "applied": False,
            },
            {
                "id": "job-2",
                "company": "CloudScale Systems",
                "title": "Staff Backend Engineer",
                "location": "São Paulo (Hybrid)",
                "description": (
                    "Lead distributed API architecture in Python and Go, mentoring engineers "
                    "on Docker, AWS, observability, and high-throughput PostgreSQL workloads."
                ),
                "url": "https://jobs.example.com/cloudscale/staff-backend",
                "applied": False,
            },
            {
                "id": "job-3",
                "company": "LegacyRetail Corp",
                "title": "Junior PHP Storefront Maintainer",
                "location": "On-site (Lisbon)",
                "description": (
                    "Maintain an existing WordPress and PHP e-commerce storefront with on-site "
                    "retail support shifts."
                ),
                "url": "https://jobs.example.com/legacyretail/php-maintainer",
                "applied": False,
            },
        ],
        "jira_issues": [
            {
                "key": "PLAT-101",
                "summary": "Implement Redis caching for webhook idempotency keys",
                "status": "In Progress",
                "story_points": 5.0,
            },
            {
                "key": "PLAT-102",
                "summary": "Investigate checkout webhook 504 timeout regression",
                "status": "In Progress",
                "story_points": 3.0,
            },
            {
                "key": "PLAT-103",
                "summary": "Add structured OpenTelemetry tracing to agent runner",
                "status": "To Do",
                "story_points": 3.0,
            },
            {
                "key": "OPS-204",
                "summary": "Review weekly database backup verification alerts",
                "status": "In Review",
                "story_points": 2.0,
            },
        ],
        "drafts": [],
        "sent_emails": [],
        "applications": [],
        "worklogs": [],
        "action_log": [],
    }


_REQUIRED_LIST_KEYS = (
    "emails",
    "jobs",
    "jira_issues",
    "drafts",
    "sent_emails",
    "applications",
    "worklogs",
    "action_log",
)


class MockStore:
    """File-backed JSON store for mock emails, jobs, Jira tickets, and logs."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def load(self) -> dict[str, Any]:
        """Load current mock state from disk, seeding it on first access."""
        if not self.path.exists():
            return self.reset()

        data = json.loads(self.path.read_text(encoding="utf-8"))
        seed = _default_seed_data()
        for key in _REQUIRED_LIST_KEYS:
            if key not in data or not isinstance(data[key], list):
                data[key] = copy.deepcopy(seed[key])
        return data

    def save(self, data: dict[str, Any]) -> None:
        """Persist mock state atomically as formatted UTF-8 JSON."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(data, indent=2, ensure_ascii=False)
        fd, tmp_name = tempfile.mkstemp(
            dir=self.path.parent,
            prefix=f".{self.path.name}.",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
                tmp_file.write(payload)
            os.replace(tmp_name, self.path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    def reset(self) -> dict[str, Any]:
        """Replace state on disk with fresh default seed data."""
        data = _default_seed_data()
        self.save(data)
        return data

    def append_action_log(self, kind: str, detail: dict[str, Any]) -> None:
        """Append a timestamped action record to `action_log`."""
        data = self.load()
        data["action_log"].append(
            {
                "timestamp": _utc_now_iso(),
                "kind": kind,
                "detail": detail,
            }
        )
        self.save(data)


class MockEmailClient:
    """Mock `EmailClient` backed by `MockStore`."""

    def __init__(self, store: MockStore) -> None:
        self._store = store

    def list_unread(self) -> list[EmailMessage]:
        data = self._store.load()
        return [
            EmailMessage.model_validate(item)
            for item in data["emails"]
            if not item.get("is_read", False)
        ]

    def create_draft(self, draft: EmailDraft) -> dict[str, Any]:
        data = self._store.load()
        record = {
            "id": f"draft-{uuid.uuid4().hex[:8]}",
            "created_at": _utc_now_iso(),
            **draft.model_dump(),
        }
        data["drafts"].append(record)
        self._store.save(data)
        self._store.append_action_log("email_draft_created", record)
        return record

    def send_email(self, draft: EmailDraft) -> dict[str, Any]:
        data = self._store.load()
        record = {
            "id": f"sent-{uuid.uuid4().hex[:8]}",
            "sent_at": _utc_now_iso(),
            **draft.model_dump(),
        }
        data["sent_emails"].append(record)
        for email in data["emails"]:
            if email.get("id") == draft.email_id:
                email["is_read"] = True
        self._store.save(data)
        self._store.append_action_log("email_sent", record)
        return record


class MockJobsClient:
    """Mock `JobsClient` backed by `MockStore`."""

    def __init__(self, store: MockStore) -> None:
        self._store = store

    def list_matching_jobs(self) -> list[JobListing]:
        data = self._store.load()
        return [
            JobListing.model_validate(item)
            for item in data["jobs"]
            if not item.get("applied", False)
        ]

    def submit_application(self, application: JobApplicationDraft) -> dict[str, Any]:
        data = self._store.load()
        record = {
            "id": f"app-{uuid.uuid4().hex[:8]}",
            "submitted_at": _utc_now_iso(),
            **application.model_dump(),
        }
        data["applications"].append(record)
        for job in data["jobs"]:
            if job.get("id") == application.job_id:
                job["applied"] = True
        self._store.save(data)
        self._store.append_action_log("job_application_submitted", record)
        return record


class MockJiraClient:
    """Mock `JiraClient` backed by `MockStore`."""

    def __init__(self, store: MockStore) -> None:
        self._store = store

    def get_my_issues(self) -> list[JiraIssue]:
        data = self._store.load()
        return [JiraIssue.model_validate(item) for item in data["jira_issues"]]

    def log_worklog(self, entry: JiraWorklogEntry) -> dict[str, Any]:
        data = self._store.load()
        record = {
            "id": f"wl-{uuid.uuid4().hex[:8]}",
            "logged_at": _utc_now_iso(),
            **entry.model_dump(),
        }
        data["worklogs"].append(record)
        self._store.save(data)
        self._store.append_action_log("jira_worklog_logged", record)
        return record

    def get_worklogs_for_date(self, target_date: str) -> list[JiraWorklogEntry]:
        data = self._store.load()
        return [
            JiraWorklogEntry.model_validate(item)
            for item in data["worklogs"]
            if item.get("date") == target_date
        ]


def get_mock_clients(
    store: MockStore | None = None,
) -> tuple[MockEmailClient, MockJobsClient, MockJiraClient]:
    """Build the default tuple of mock clients sharing a single `MockStore`."""
    active_store = store if store is not None else MockStore(get_settings().mock_state_path)
    return (
        MockEmailClient(active_store),
        MockJobsClient(active_store),
        MockJiraClient(active_store),
    )

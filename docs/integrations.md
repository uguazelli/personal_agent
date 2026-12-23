# Integrations & Swapping Real Adapters

Every LangGraph node in PersonalAgent communicates with external services through
the `Protocol` interfaces in `personal_agent/integrations/base.py`:

- `EmailClient` (`list_unread`, `create_draft`, `send_email`)
- `JobsClient` (`list_matching_jobs`, `submit_application`)
- `JiraClient` (`get_my_issues`, `log_worklog`, `get_worklogs_for_date`)

By default, `personal_agent/integrations/mock.py` provides JSON-backed implementations persisted
at `MOCK_STATE_PATH` (`data/mock_state.json`). You can run every workflow safely
without touching real inboxes or Jira tickets.

## Swapping in Gmail (`EmailClient`)

1. Create `personal_agent/integrations/gmail.py` implementing `EmailClient`.
2. Authenticate using OAuth2 desktop credentials (`google-api-python-client`,
   `google-auth-oauthlib`) with scopes:
   - `https://www.googleapis.com/auth/gmail.readonly`
   - `https://www.googleapis.com/auth/gmail.compose`
   - `https://www.googleapis.com/auth/gmail.send`
3. Map Gmail API responses to the shared Pydantic models:
   - `list_unread()`: query `is:unread in:inbox`, decode headers (`From`, `Subject`,
     `Date`) and plain-text MIME body into `EmailMessage`.
   - `create_draft(draft)`: base64url-encode an RFC 2822 message (`To`, `Subject`,
     body) and call `users().drafts().create(userId="me", body=...)`.
   - `send_email(draft)`: call `users().messages().send(...)` and mark the
     original thread read if desired.
4. Wire your `GmailEmailClient` into `AgentRunner` / `build_supervisor_graph()`
   in place of `MockEmailClient`.

> **Safety tip:** Keep the LangGraph `interrupt()` human-approval gate enabled
> before `send_email()` runs, and consider calling `create_draft()` first while
> validating real prompts.

## Swapping in Jira Cloud (`JiraClient`)

1. Create `personal_agent/integrations/jira_cloud.py` implementing `JiraClient`.
2. Add environment variables to `.env` (and `Settings` in `personal_agent/config/settings.py`):
   - `JIRA_BASE_URL=https://your-org.atlassian.net`
   - `JIRA_EMAIL=you@company.com`
   - `JIRA_API_TOKEN=...`
3. Use `httpx` with HTTP Basic Auth `(JIRA_EMAIL, JIRA_API_TOKEN)`:
   - `get_my_issues()`: `GET /rest/api/3/search/jql` with
     `jql=assignee = currentUser() AND statusCategory != Done`, mapping results
     into `JiraIssue` (including your instance's story-points custom field, e.g.
     `customfield_10016`).
   - `log_worklog(entry)`: `POST /rest/api/3/issue/{entry.issue_key}/worklog`
     with `timeSpentSeconds = int(entry.hours * 3600)`, `started` formatted as
     ISO-8601 timestamp for `entry.date`, and an Atlassian Document Format (ADF)
     `comment`.
   - `get_worklogs_for_date(target_date)`: query worklogs for your assigned
     issues and filter entries authored by `currentUser()` matching
     `target_date` (`YYYY-MM-DD`).
4. Replace `MockJiraClient` when constructing your graph or runner.

## Swapping in a Real Jobs Adapter (`JobsClient`)

Because many job boards restrict automated submissions, the safest real-world
pattern is:

- Implement `list_matching_jobs()` against an RSS feed, Greenhouse/Lever public
  board API, or Gmail job-alert parser.
- Have `submit_application()` save the approved cover note locally and/or send a
  follow-up draft email via `EmailClient` unless the target board exposes an
  official application API.

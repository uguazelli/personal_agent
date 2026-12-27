# Spec 009: Email Job Opportunity Watcher (3x/day)

- **Status:** `implemented`
- **Date:** 2026-12-27
- **Skill Impact:** `update skills/LangGraph-init/SKILL.md (add email_job_watch subgraph & imap_email.py)`

## 1. Context & Problem
The repository currently has an `email_jobs` subgraph that fetches both emails and job listings, drafts replies/cover notes, and pauses at HITL `interrupt()`. There is no real email adapter wired yet (`UnconfiguredEmailClient` returns `[]`), and no lightweight, silent-when-empty monitor to check unread emails for job opportunities 3 times a day and send well-formatted Telegram alerts.

## 2. Goals
- Add a read-only `ImapEmailClient` (stdlib `imaplib` + `email`, zero new dependencies) satisfying `EmailClient`.
- Add a dedicated, lightweight `email_job_watch` LangGraph subgraph (`nodes.py` + `graph.py`) that:
  1. Fetches unread emails via `EmailClient.list_unread()`.
  2. Filters out already-seen `email_id`s persisted in SQLite (`notified_emails`).
  3. Skips the LLM call when there are no unseen emails.
  4. Classifies unseen emails using the `triage` LLM role + `config/profile.yaml`.
  5. Marks all classified unseen emails as seen so non-job emails are not re-evaluated.
  6. Formats a clean, easy-to-read Telegram HTML alert containing company, role, fit score (0–100), sender, subject, and brief reason when 1+ opportunities match.
- Schedule `email_job_watch_3x` daily at **07:00, 11:00, and 16:00** (`0 7,11,16 * * *`) in `TIMEZONE` (`America/Sao_Paulo`).
- Stay completely **silent** on Telegram when 0 new job opportunities are found.
- Export `email_job_watch` in `studio.py`, `langgraph.json`, `supervisor.py`, `agents_registry.py`, and FastAPI `VALID_TASKS`.
- Document `IMAP_*` variables in both `.env.example` and `.env` (without modifying existing secrets).

## 3. Non-Goals
- Sending email replies or submitting job applications from this watcher (remains in `email_jobs` behind HITL `interrupt()`).
- Gmail OAuth2 setup (IMAP with App Password covers Gmail and other providers with zero new deps).
- Modifying existing `email_jobs` or `jira_hours` workflows.

## 4. Proposed Design
- `personal_agent/state.py`: add `EmailJobWatchState`.
- `personal_agent/config/settings.py`: add `imap_host`, `imap_port`, `imap_username`, `imap_password`, `imap_mailbox`.
- `personal_agent/integrations/imap_email.py`: `ImapEmailClient` + `build_default_email_client(settings)`.
- `personal_agent/graphs/email_job_watch/{__init__,nodes,graph}.py`: 2-file subgraph (`fetch_unread → filter_seen → classify_opportunities → (format_notification | END)`).
- `personal_agent/agents_registry.py`: add `JOB_WATCH_PROMPT` and `email_job_watch` `AgentSpec`.
- `personal_agent/graphs/supervisor.py`: add `"email_job_watch"` intent and subgraph node.
- `personal_agent/studio.py` & `langgraph.json`: export `email_job_watch_graph`.
- `personal_agent/runner.py`: add `notified_emails` SQLite table + in-memory cache, wire `build_default_email_client`, extend `ScheduledTask`, include `should_notify` and `opportunities` in responses.
- `personal_agent/scheduler.py`: add `email_job_watch_3x` (`0 7,11,16 * * *`) and skip `on_run_complete` when `task == "email_job_watch"` and `not run.get("should_notify")`.
- `personal_agent/telegram_bot.py`: render rich HTML job alerts safely with `html.escape()`, add `/watch` command, and skip silent watcher runs in `notify_run`.
- `personal_agent/api/app.py`: add `"email_job_watch"` to `VALID_TASKS` and `GET /` `graphs`.

## 5. Acceptance Criteria
- [x] `ImapEmailClient` parses unread MIME messages (headers + text/plain or stripped HTML fallback) with `readonly=True` and refuses writes.
- [x] Empty inbox or all-seen inbox skips the LLM call completely (`should_notify=False`).
- [x] Non-job emails are marked seen and produce no Telegram alert (`should_notify=False`).
- [x] Job opportunity emails produce `should_notify=True` and a richly formatted HTML Telegram message with company, role, score, sender, subject, and reason (escaped safely).
- [x] Scheduler runs `email_job_watch_3x` at 07:00, 11:00, and 16:00 all 7 days (`0 7,11,16 * * *`).
- [x] All Docker checks pass (`ruff check personal_agent tests`, `pytest -v`).

## 6. Verification Plan
```bash
docker compose run --rm app ruff check personal_agent tests
docker compose run --rm app pytest -v
```
Verified on 2026-12-27:
- `ruff check personal_agent tests`: `All checks passed!`
- `pytest -v`: `37 passed in 12.28s`

## 7. Skill Evolution Checklist
- [x] Update `skills/LangGraph-init/SKILL.md` with `email_job_watch/` and `imap_email.py` (v1.9.0)
- [x] Update `AGENTS.md` repository map

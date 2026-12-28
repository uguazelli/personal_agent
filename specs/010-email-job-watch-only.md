# Spec 010: Simplify Project to Email Job Watch Only

- **Status:** `implemented`
- **Date:** 2026-12-27
- **Skill Impact:** `update skills/LangGraph-init/SKILL.md (document single-graph direct-runner pattern in Changelog v1.10.0)`

## 1. Context & Problem
This repository exists primarily for **learning LangGraph architecture**. Currently, three additional graphs (`supervisor` + `direct_chat`, `email_jobs`, and `jira`) plus their state schemas, reusable tool factories, adapter protocols, HITL `interrupt()`/`resume` plumbing, prompt registry entries, config roles, scheduler jobs, Telegram commands, API routes, and tests sit alongside `email_job_watch`.

That extra surface area adds cognitive overhead when studying how `email_job_watch` works end-to-end. Removing every parent, sibling, and child graph and dependency unrelated to `email_job_watch` leaves a small, readable, single-purpose LangGraph learning project.

## 2. Goals
- Remove all parent, sibling, and child graphs other than `email_job_watch` (`supervisor`, `direct_chat`, `email_jobs`, and `jira`).
- Remove every dependency, state schema, `Protocol`/adapter, `@tool` factory, prompt registry entry, config role/section, scheduler job, API route, Telegram command, and test exclusively tied to those removed graphs.
- Promote `email_job_watch` to the sole standalone top-level graph compiled directly by `AgentRunner` and exported by `personal_agent/studio.py` / `langgraph.json`.
- Keep the complete `email_job_watch` learning path working end-to-end:
  - Read-only `ImapEmailClient` + `UnconfiguredEmailClient`
  - SQLite checkpointer (`AsyncSqliteSaver`) + `notified_emails` deduplication
  - OpenRouter multi-model factory (`triage` role via `config/models.yaml`)
  - APScheduler 3x/day cron (`0 7,11,16 * * *`)
  - Silent-when-empty Telegram HTML alerts (`/watch` + `notify_run`)
  - FastAPI JSON API (`GET /`, runs, trigger, webhook, scheduler status)
  - LangGraph Studio (`langgraph dev` on port `2024`)
- Update `AGENTS.md`, `README.md`, `docs/LEARNING_GUIDE.md`, `docs/integrations.md`, and `skills/LangGraph-init/SKILL.md` to reflect the simplified single-graph architecture.

## 3. Non-Goals
- Adding new features or new graphs.
- Changing `email_job_watch`'s 4-node graph behavior (`fetch_unread → filter_seen → classify_opportunities → (format_notification | END)`), IMAP fetching logic, or Telegram HTML card formatting.
- Removing multi-provider LLM factory support (`personal_agent/config/models.py`), `RuntimeConfigStore` (`personal_agent/config/runtime.py`), SQLite checkpointing, APScheduler, Telegram bot, or LangGraph Studio (`docker-compose.yml` `studio` service).

## 4. Proposed Design

### Files to Delete
- `personal_agent/graphs/supervisor.py`
- `personal_agent/graphs/email_jobs/` (`__init__.py`, `nodes.py`, `graph.py`)
- `personal_agent/graphs/jira/` (`__init__.py`, `nodes.py`, `graph.py`)
- `personal_agent/tools/` (`__init__.py`, `email.py`, `jira.py`) — only used by `supervisor`'s `direct_chat` `ToolNode` and `agents_registry.py`
- `personal_agent/agents_registry.py` — inline `JOB_WATCH_PROMPT` and a small `_resolve_job_watch_prompt()` helper into `personal_agent/graphs/email_job_watch/nodes.py`
- `tests/test_graphs.py`
- `tests/test_tools.py`

### Files to Simplify / Update
- **Graph exports & wiring**
  - `langgraph.json` & `personal_agent/studio.py`: export only `email_job_watch` (`email_job_watch_graph`, compiled with `checkpointer=None`).
  - `personal_agent/graphs/__init__.py`: export only `build_email_job_watch_graph`.
  - `personal_agent/graphs/email_job_watch/nodes.py`: inline `JOB_WATCH_PROMPT` and `_resolve_job_watch_prompt()` (preserving `prompt_overrides_provider` support).
- **State schema**
  - `personal_agent/state.py`: keep only `EmailJobWatchState` + `utc_now_iso`, `dump_item`, `make_trace_entry`, `append_trace`; remove `AgentState`, `EmailJobsState`, and `JiraState`.
- **Integrations**
  - `personal_agent/integrations/base.py`: keep only `EmailMessage` and read-only `EmailClient` (`list_unread()`); remove `EmailDraft`, `JobListing`, `JobApplicationDraft`, `JiraIssue`, `JiraWorklogEntry`, `JobsClient`, and `JiraClient`.
  - `personal_agent/integrations/unconfigured.py`: keep only `UnconfiguredEmailClient` (`list_unread() -> []`); remove `IntegrationNotConfiguredError`, `UnconfiguredJobsClient`, and `UnconfiguredJiraClient`.
  - `personal_agent/integrations/imap_email.py`: remove unused `create_draft()` and `send_email()` methods.
  - `personal_agent/integrations/__init__.py`: export only `EmailClient`, `EmailMessage`, `ImapEmailClient`, `UnconfiguredEmailClient`, and `build_default_email_client`.
- **Runtime, Scheduler, Telegram & API**
  - `personal_agent/runner.py`: compile `build_email_job_watch_graph` directly with `AsyncSqliteSaver` and `notified_emails` deduplication; remove `jobs_client`, `jira_client`, `start_run()`, `resume_run()`, `_extract_pending_interrupt()`, and `Command`; narrow `ScheduledTask = Literal["email_job_watch"]`; expose `run_watch(source="user", thread_id=None, prompt=None)` and `trigger_scheduled(task="email_job_watch", prompt=None)`.
  - `personal_agent/scheduler.py`: keep only `email_job_watch_3x` (`0 7,11,16 * * *`) in `JOB_SPECS`; remove `email_jobs_morning` and `jira_hours_eod`.
  - `personal_agent/telegram_bot.py`: keep fail-closed allowlist, `/start`, `/help`, `/watch`, silent-when-empty `notify_run()`, and `format_job_opportunities_html()`; remove `/emails`, `/jira`, `/pending`, `_on_text`, `_on_callback`, `_callback_threads`, `format_approval_message()`, and `_build_approval_keyboard()`.
  - `personal_agent/api/app.py`: narrow `VALID_TASKS = ("email_job_watch",)` and `GET /` `graphs: ["email_job_watch"]`; keep `GET /`, `GET /api/runs`, `GET /api/runs/{thread_id}`, `POST /api/trigger/{task}`, `POST /api/webhooks/{task}`, and `GET /api/scheduler`; remove `POST /api/chat`, `ChatRequest`, `POST /api/runs/{thread_id}/resume`, and `ResumeRequest`.
- **Configuration**
  - `config/models.yaml`: keep only the `triage` role.
  - `config/profile.yaml`: keep `user` and `job_preferences`; remove the `jira` section.
  - `personal_agent/config/settings.py`: remove `get_daily_jira_target_hours()` and the `daily_jira_target_hours` default in `load_profile()`.
  - `.env.example`: remove stale `MOCK_STATE_PATH`.
- **Tests**
  - `tests/fakes.py`: keep only `default_emails()` and read-only `FakeEmailClient`.
  - Update `tests/test_email_job_watch.py`, `tests/test_integrations.py`, `tests/test_models.py`, `tests/test_models_and_providers_ui.py`, `tests/test_api.py`, `tests/test_agents_and_triggers.py`, and `tests/test_telegram_and_settings.py` to match the simplified single-graph surface.
- **Docs & Standard Skill**
  - Update `AGENTS.md`, `README.md`, `docs/LEARNING_GUIDE.md`, `docs/integrations.md`, and `skills/LangGraph-init/SKILL.md` (Changelog v1.10.0).

### Open Decisions to Align Before Implementation
1. **HITL resume endpoints & buttons:** Drop `resume_run()`, `POST /api/runs/{thread_id}/resume`, Telegram `/pending`, and inline Approve/Reject buttons (since `email_job_watch` has no `interrupt()`).
2. **Supervisor chat entry points:** Drop `POST /api/chat` and the Telegram free-form text handler (since `supervisor` is removed); trigger runs via `/watch`, `POST /api/trigger/email_job_watch`, `POST /api/webhooks/email_job_watch`, APScheduler, or LangGraph Studio.
3. **Read-only `EmailClient` & module cleanup:** Narrow `EmailClient` to `list_unread()` only and delete `personal_agent/tools/` and `personal_agent/agents_registry.py`.

## 5. Acceptance Criteria
- [x] Only `personal_agent/graphs/email_job_watch/` exists under `personal_agent/graphs/`; `supervisor.py`, `email_jobs/`, `jira/`, `personal_agent/tools/`, `personal_agent/agents_registry.py`, `tests/test_graphs.py`, and `tests/test_tools.py` are deleted.
- [x] `langgraph.json` and `personal_agent/studio.py` export only `email_job_watch`.
- [x] `EmailClient` is read-only (`list_unread()` only), and `JobsClient`, `JiraClient`, and unused draft/send/worklog models are removed.
- [x] `AgentRunner` compiles `build_email_job_watch_graph` directly with SQLite checkpointing and `notified_emails` deduplication.
- [x] `scheduler.py` schedules only `email_job_watch_3x` (`0 7,11,16 * * *`), FastAPI serves only `email_job_watch`-relevant endpoints, and Telegram exposes only `/start`, `/help`, `/watch`, and silent-when-empty HTML job alerts.
- [x] No dangling references remain to `supervisor`, `direct_chat`, `email_jobs`, `jira`, `JobsClient`, `JiraClient`, `personal_agent.tools`, or `agents_registry` in code, config, or tests.
- [x] `AGENTS.md`, `README.md`, `docs/LEARNING_GUIDE.md`, `docs/integrations.md`, and `skills/LangGraph-init/SKILL.md` (v1.10.0) reflect the simplified architecture.
- [x] `ruff check personal_agent tests` and `pytest -v` pass cleanly in Docker.

## 6. Verification Plan
```bash
docker compose run --rm app ruff check personal_agent tests
docker compose run --rm app pytest -v
docker compose run --rm studio python -c "import json, personal_agent.studio as s; cfg = json.load(open('langgraph.json')); assert list(cfg['graphs']) == ['email_job_watch']; assert s.email_job_watch_graph is not None; print('OK')"
```
Verified on 2026-12-27:
- `ruff check personal_agent tests`: `All checks passed!`
- `pytest -v`: `26 passed in 2.39s`
- `studio` export & `langgraph.json` check: `OK` (note: `langgraph.json` is bind-mounted in the `studio` service; rebuild `app` with `docker compose build` if you want the baked-in copy refreshed in the `app` image)
- Dangling-reference grep across `personal_agent/`, `tests/`, `langgraph.json`, `config/`: clean (only negative assertions in tests)

## 7. Skill Evolution Checklist
- [x] Reviewed whether this change alters the reusable standard in `skills/LangGraph-init/SKILL.md` (updated to v1.10.0)
- [x] Updated `AGENTS.md` repository map if folders or rules changed

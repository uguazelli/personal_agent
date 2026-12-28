# Spec 012: Dead Code Cleanup & Study-First Simplification

- **Status:** `implemented`
- **Date:** 2026-12-27
- **Skill Impact:** `update skills/LangGraph-init/SKILL.md (Changelog v1.12.0: study-first single-workflow simplification — graph-owned stdlib sqlite3 dedup, OpenRouter-only models.py, direct with_structured_output, operator.add reducer, flat routes/scheduler/adapters)`

## 1. Context & Problem
After Specs 010 and 011 narrowed the repository to `email_job_watch` + Telegram, leftover dead code, multi-provider/multi-task scaffolding, duplicated test stubs, and a `load_profile()` schema mismatch still remain. Because this repository is primarily for studying LangGraph architecture, clarity and readability take priority over speculative abstractions and multi-feature boilerplate.

## 2. Goals
- **Delete all genuinely dead code:**
  - `TelegramBotService.status()` and `self._last_error`
  - `EmailJobWatchState.messages` (`add_messages`) and `source`
  - `dump_item()` in `personal_agent/state.py`
  - Unused `checkpointer: Any | None = None` parameter on `build_email_job_watch_graph()`
  - Unused `deps` parameter on `format_notification()` (`# noqa: ARG001`)
  - Unused `api.state.settings`, `api.state.runner`, `api.state.scheduler`, and `api.state.telegram_bot` assignments
  - Unused re-exports in `personal_agent/config/__init__.py`
  - Unused dependencies (`langgraph-checkpoint-sqlite`, `python-dotenv`) and Pyrefly ignores (`dotenv`, `starlette`) in `pyproject.toml` (plus updating the stale `"HITL approvals"` description)
- **Fix leftover bugs & mismatches:**
  - Fix the `load_profile()` flat-vs-nested schema bug so stale empty flat defaults (`name: "Developer"`, `target_roles: []`, `skills: []`, `preferred_locations: []`) stop leaking into LLM prompts alongside the real nested `config/profile.yaml` data.
  - Redact `imap_password` in `_redact_secrets()` (and drop unused provider keys from redaction).
- **Align naming with actual behavior:**
  - Rename `EmailClient.list_unread()` → `list_recent()` and node `fetch_unread` → `fetch_emails`.
  - Drop unused `EmailMessage.is_read` and `_extract_seen_flag()` in `imap_email.py`.
- **Simplify for studyability (Option B):**
  - Trim `personal_agent/config/models.py` (~247 → ~65 lines): keep OpenRouter-only `get_llm(role)`, `load_model_configs()`, and `safe_model_label()`. Drop unused `openai`, `gemini`, `anthropic`, and `ollama` branches (plus their env vars in `settings.py` and optional extras in `pyproject.toml`), `invoke_structured()`, and `_extract_json_text()`.
  - Call `await llm.with_structured_output(JobOpportunityBatch).ainvoke(prompt_messages)` directly in `nodes.py`.
  - Replace the 25-line `append_trace()` loop in `state.py` with `Annotated[list[dict[str, Any]], operator.add]`.
  - Fold the 3-line `UnconfiguredEmailClient` into `personal_agent/integrations/base.py` and delete `personal_agent/integrations/unconfigured.py`.
  - Flatten `scheduler.py`'s single-job `JOB_SPECS` loop into clean single-job constants.
  - Flatten `api/app.py`: drop `VALID_TASKS` / `{task}` path parameter and `POST /api/webhooks/{task}` + `WEBHOOK_SECRET`; expose direct `POST /api/trigger/email_job_watch`, `GET /api/scheduler`, and `GET /`.
  - Keep `format_notification` and the conditional edge (`classify_opportunities -> format_notification | END`) so the graph still demonstrates LangGraph conditional routing and produces plain-text output for API/Studio.
  - Rename default `sqlite_db_path` from `data/checkpoints.db` to `data/notified_emails.db` (existing `.env` overrides continue working).
  - Move SQLite `notified_emails` deduplication directly into `graphs/email_job_watch/nodes.py` via stdlib `sqlite3` so deduplication works identically in FastAPI, Telegram, APScheduler, and LangGraph Studio; drop `aiosqlite` and `is_seen`/`mark_seen` callbacks.
  - Delete `personal_agent/runner.py` (`AgentRunner`) completely: default `email_client` inside `build_email_job_watch_graph()` and call `await graph.ainvoke({})` directly from FastAPI, APScheduler, and Telegram.
- **Clean tests & docs:**
  - Consolidate `FakeStructuredLLM` into `tests/fakes.py` (implementing `with_structured_output()` directly).
  - Delete `tests/test_agents_and_triggers.py` and rename `tests/test_telegram_and_settings.py` → `tests/test_telegram.py`.
  - Remove tombstone 404 assertions and references to deleted tasks/fields (`email_jobs`, `jira_hours`, `daily_jira_target_hours`).
  - Update `README.md`, `docs/LEARNING_GUIDE.md`, `docs/integrations.md`, `AGENTS.md`, and `skills/LangGraph-init/SKILL.md`.

## 3. Non-Goals
- Changing IMAP fetching behavior (`SINCE` + `lookback_days` + `BODY.PEEK[]`).
- Changing SQLite `notified_emails` deduplication logic.
- Changing `JOB_WATCH_PROMPT` text.
- Changing the 3x/day cron schedule (`0 7,11,16 * * *`).
- Changing Telegram HTML card formatting or the `/scan_job_emails` command.
- Adding new features, LLM providers, or HITL flows.

## 4. Proposed Design

### Alignment Decisions to Confirm Before Implementation
1. **Drop `POST /api/webhooks/{task}` + `WEBHOOK_SECRET`:** Keeps `api/app.py` minimal with just `POST /api/trigger/email_job_watch`, `GET /api/scheduler`, and `GET /`.
2. **Keep `format_notification` node & conditional edge:** Even though Telegram renders its own HTML cards, keeping `classify_opportunities -> format_notification | END` preserves a clear conditional-edge teaching example and supplies plain-text `assistant_message` for FastAPI and LangGraph Studio.

### File-by-File Changes

| Action | Path | Summary |
| --- | --- | --- |
| **Delete** | `personal_agent/runner.py` | Removed `AgentRunner` wrapper; entry points invoke `await graph.ainvoke({})` directly. |
| **Delete** | `personal_agent/integrations/unconfigured.py` | Fold `UnconfiguredEmailClient` into `base.py`. |
| **Delete** | `tests/test_agents_and_triggers.py` | Named after deleted UI; duplicated `GET /` test and tested removed tasks. |
| **Rename** | `tests/test_telegram_and_settings.py` → `tests/test_telegram.py` | Remove stale `_and_settings` naming; keep allowlist, command, and silent-notify tests. |
| **Edit** | `personal_agent/state.py` | Drop `messages`, `source`, `dump_item()`, and `append_trace()`; use `Annotated[list[dict[str, Any]], operator.add]` for `trace`. |
| **Edit** | `personal_agent/config/__init__.py` | Clear unused re-exports (minimal package docstring only). |
| **Edit** | `personal_agent/config/settings.py` | Remove unused provider keys (`google`, `anthropic`, `openai`, `ollama_base_url`) and `webhook_secret`; rename default `sqlite_db_path` to `data/notified_emails.db`; fix `load_profile()` defaults to match nested `config/profile.yaml` (`user`, `job_preferences`). |
| **Edit** | `personal_agent/config/models.py` | Trim to OpenRouter-only `get_llm(role)`, `load_model_configs()`, `get_model_label()`, and `safe_model_label()`; drop direct provider branches, `invoke_structured()`, and `_extract_json_text()`. |
| **Edit** | `personal_agent/integrations/base.py` | Rename `list_unread()` → `list_recent()`, drop `EmailMessage.is_read`, and include `UnconfiguredEmailClient`. |
| **Edit** | `personal_agent/integrations/imap_email.py` | Implement `list_recent()`, drop `_extract_seen_flag()` and `is_read`, update import of `UnconfiguredEmailClient`. |
| **Edit** | `personal_agent/integrations/__init__.py` | Update import path for `UnconfiguredEmailClient`. |
| **Edit** | `personal_agent/graphs/email_job_watch/nodes.py` | Rename `fetch_unread` → `fetch_emails` (calling `list_recent()` + `e.model_dump()`); remove `messages` writes; drop `deps` from `format_notification()`; call `await llm.with_structured_output(JobOpportunityBatch).ainvoke(prompt_messages)` directly. |
| **Edit** | `personal_agent/graphs/email_job_watch/graph.py` | Drop unused `checkpointer` param; register `fetch_emails` and plain `format_notification` (without `partial(..., deps=deps)`). |
| **Edit** | `personal_agent/runner.py` | Invoke graph with `{}` instead of `{"source": source}` (keep returning `source` from `run_watch()`). |
| **Edit** | `personal_agent/scheduler.py` | Flatten `JOB_SPECS` loop into single-job constants (`JOB_ID`, `JOB_NAME`, `JOB_CRON`, `JOB_SCHEDULE`). |
| **Edit** | `personal_agent/telegram_bot.py` | Remove dead `status()` method and `self._last_error`. |
| **Edit** | `personal_agent/api/app.py` | Drop `VALID_TASKS`, `{task}` path param, `POST /api/webhooks/{task}`, unused `api.state.*` assignments; expose `POST /api/trigger/email_job_watch`; update `_redact_secrets()` to redact `openrouter_api_key`, `telegram_bot_token`, and `imap_password`. |
| **Edit** | `personal_agent/studio.py` | Remove `checkpointer=None` argument from `build_email_job_watch_graph()`. |
| **Edit** | `config/models.yaml` | Update header comments to reflect OpenRouter-only routing. |
| **Edit** | `.env.example` | Remove unused direct provider keys and `WEBHOOK_SECRET`; update `SQLITE_DB_PATH=data/notified_emails.db`. |
| **Edit** | `pyproject.toml`, `uv.lock` | Remove `langgraph-checkpoint-sqlite`, `python-dotenv`, unused optional extras (`gemini`, `anthropic`, `ollama`), and Pyrefly ignores (`dotenv`, `starlette`, unused provider SDKs); update package description. |
| **Edit** | `tests/fakes.py`, `tests/test_api.py`, `tests/test_email_job_watch.py`, `tests/test_integrations.py`, `tests/test_models.py` | Add shared `FakeStructuredLLM` with `with_structured_output()`; update `FakeEmailClient` to `list_recent()`; remove tombstone 404/`email_jobs`/`jira_hours`/`daily_jira_target_hours` assertions. |
| **Edit** | `README.md`, `docs/LEARNING_GUIDE.md`, `docs/integrations.md`, `AGENTS.md`, `skills/LangGraph-init/SKILL.md` | Sync docs and bump `LangGraph-init` skill to `v1.12.0`. |

## 5. Acceptance Criteria
- [x] All dead code listed in Section 2 is removed (`status()`, `_last_error`, `messages`, `source`, `dump_item()`, `checkpointer`, `format_notification` `deps`, `api.state.*`, `config/__init__.py` re-exports, unused deps).
- [x] `load_profile()` returns nested `user` / `job_preferences` structure matching `config/profile.yaml` with no flat leftover keys.
- [x] `_redact_secrets()` redacts `openrouter_api_key`, `telegram_bot_token`, and `imap_password`.
- [x] `EmailClient.list_recent()` and `fetch_emails` are used consistently; `EmailMessage.is_read` and `_extract_seen_flag()` are gone.
- [x] `personal_agent/config/models.py` is OpenRouter-only (102 lines) with no direct provider branches, `invoke_structured()`, or `_extract_json_text()`.
- [x] `classify_opportunities` calls `llm.with_structured_output(JobOpportunityBatch).ainvoke(...)` directly.
- [x] `EmailJobWatchState.trace` uses `Annotated[list[dict[str, Any]], operator.add]`.
- [x] `personal_agent/integrations/unconfigured.py` is deleted (`UnconfiguredEmailClient` lives in `base.py`).
- [x] `scheduler.py` uses flat single-job constants and `api/app.py` exposes direct `POST /api/trigger/email_job_watch` (no `VALID_TASKS` or `/api/webhooks`).
- [x] `format_notification` node and conditional edge remain intact.
- [x] `pyproject.toml` and `uv.lock` no longer include `langgraph-checkpoint-sqlite`, `python-dotenv`, or unused provider extras.
- [x] `tests/fakes.py` hosts the single shared `FakeStructuredLLM`; `tests/test_agents_and_triggers.py` is deleted; `tests/test_telegram.py` replaces `tests/test_telegram_and_settings.py`; no tombstone assertions remain.
- [x] `docker compose build`, `ruff check personal_agent tests`, `pytest -v`, and the Studio graph import check all pass.

## 6. Verification Plan
```bash
docker compose build
docker compose run --rm app ruff check personal_agent tests
docker compose run --rm app pytest -v
docker compose run --rm studio python -c "import json, personal_agent.studio as s; cfg = json.load(open('langgraph.json')); assert list(cfg['graphs']) == ['email_job_watch']; assert s.email_job_watch_graph is not None; print('OK')"
```
Verified on 2026-12-27:
- `uv lock` (run inside Docker): resolved 108 packages; removed 14 unused packages total (`aiosqlite`, `langgraph-checkpoint-sqlite`, `langchain-anthropic`, `langchain-google-genai`, `langchain-ollama`, `anthropic`, `google-genai`, `ollama`, etc.)
- Deleted `personal_agent/runner.py` (`AgentRunner`); `studio.py` is 13 lines; `graph.py` defaults `email_client` via `build_default_email_client()`
- `docker compose build`: built `personalagent-app` and `personalagent-studio` cleanly in 32.0s
- `docker compose run --rm app ruff check personal_agent tests`: `All checks passed!`
- `docker compose run --rm app pytest -v`: `22 passed in 2.25s`
- `studio` export & `langgraph.json` check: `OK`
- Stale-reference grep (`AgentRunner`, `runner.py`, `run_watch`, etc.) across code, tests, config, `.env.example`, `pyproject.toml`, and docs: clean

## 7. Skill Evolution Checklist
- [x] Reviewed whether this change alters the reusable standard in `skills/LangGraph-init/SKILL.md` (updated Changelog to `v1.12.0`)
- [x] Updated `AGENTS.md` repository map if folders or rules changed

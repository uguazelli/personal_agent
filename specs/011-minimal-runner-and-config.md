# Spec 011: Minimal Runner & `.env`/YAML-Only Config

- **Status:** `implemented`
- **Date:** 2026-12-27
- **Skill Impact:** `update skills/LangGraph-init/SKILL.md (Changelog v1.11.0: minimal single-graph runner without runtime_config.json)`

## 1. Context & Problem
After Spec 010 narrowed the repository to `email_job_watch` + Telegram, `personal_agent/runner.py` was still ~306 lines and `personal_agent/config/runtime.py` was ~303 lines of leftover scaffolding from the removed web Settings/Agents UI and HITL `interrupt()` approvals:
- `runs_meta` SQLite table + `list_runs` / `get_run` (only used by `GET /api/runs`)
- `AsyncSqliteSaver` checkpointer + `aget_state()` (not needed when `email_job_watch` runs to completion with no `interrupt()`)
- `RuntimeConfigStore` (`data/runtime_config.json`) dynamic overrides for models, prompts, triggers, and secrets (no UI exists to edit it)
- `trigger_scheduled(task)` dispatcher (only one task remains)

Removing that scaffolding makes the runtime and config layer small, direct, and easy to study.

## 2. Goals
- Shrink `personal_agent/runner.py` to ~90–110 lines: open SQLite for `notified_emails`, compile `build_email_job_watch_graph`, and expose `run_watch(source=...)`.
- Delete `personal_agent/config/runtime.py` and `tests/test_models_and_providers_ui.py`; configure everything directly from `.env` + `config/models.yaml` + `config/profile.yaml`.
- Remove unused override plumbing from `config/models.py`, `graphs/email_job_watch/`, `studio.py`, `scheduler.py`, `telegram_bot.py`, and `api/app.py`.
- Remove `GET /api/runs` and `GET /api/runs/{thread_id}` (LangGraph Studio handles visual run history).
- Keep all `email_job_watch` functionality intact: IMAP reading, SQLite `notified_emails` deduplication, 3x/day APScheduler cron (`0 7,11,16 * * *`), silent-when-empty Telegram HTML alerts, `/scan_job_emails` + `/` menu registration, `POST /api/trigger/email_job_watch`, `POST /api/webhooks/email_job_watch` (with `.env` `WEBHOOK_SECRET`), and `GET /api/scheduler`.

## 3. Non-Goals
- Changing `email_job_watch` node logic, prompt text, IMAP parsing, or Telegram HTML card formatting.
- Modifying `pyproject.toml` or `uv.lock`.

## 4. Proposed Design
- **Delete:**
  - `personal_agent/config/runtime.py`
  - `tests/test_models_and_providers_ui.py`
- **Config (`personal_agent/config/`, `.env.example`):**
  - `settings.py`: drop `runtime_config_path`, add `webhook_secret: str = ""`, move `parse_allowed_user_ids()` here.
  - `config/__init__.py`: export `parse_allowed_user_ids`.
  - `models.py`: remove unused `overrides` parameters.
  - `.env.example`: remove `RUNTIME_CONFIG_PATH`, add optional `WEBHOOK_SECRET=`.
- **Graph & Studio:**
  - `graphs/email_job_watch/{nodes,graph}.py`: remove `model_overrides_provider`, `prompt_overrides_provider`, and `resolve_job_watch_prompt()`; pass `JOB_WATCH_PROMPT` and `safe_model_label("triage", deps.settings.models_config_path)` directly (keep optional `checkpointer: Any | None = None` on `build_email_job_watch_graph`).
  - `studio.py`: ~20 lines calling `build_email_job_watch_graph(email_client=build_default_email_client(_settings), checkpointer=None, settings=_settings)`.
- **Runner (`personal_agent/runner.py`):**
  - Keep `aiosqlite` connection strictly for `notified_emails`.
  - Expose `startup()`, `shutdown()`, and `run_watch(source="user")`.
- **Entry points:**
  - `scheduler.py`: drop `trigger_overrides`, `reconfigure()`, `_effective_job_spec()`, `validate_cron_expression()`, `ScheduledTask`; `_run_job()` calls `runner.run_watch(source="scheduler")`.
  - `telegram_bot.py`: accept `settings: Settings | None = None` instead of `config_provider`; call `runner.run_watch(source="telegram")`; remove `restart()`.
  - `api/app.py`: drop `runtime_config_store`, `GET /api/runs`, and `GET /api/runs/{thread_id}`; redact `settings.webhook_secret`; call `runner.run_watch(source="api" | "webhook")`.
- **Tests & Docs:**
  - Update `tests/test_email_job_watch.py`, `tests/test_api.py`, `tests/test_agents_and_triggers.py`, `tests/test_telegram_and_settings.py`, and `tests/test_models.py`.
  - Update `AGENTS.md`, `README.md`, `docs/LEARNING_GUIDE.md`, and `skills/LangGraph-init/SKILL.md` (v1.11.0).

## 5. Acceptance Criteria
- [x] `personal_agent/config/runtime.py` and `tests/test_models_and_providers_ui.py` are deleted.
- [x] `personal_agent/runner.py` is 122 lines (including docstring) with no `AsyncSqliteSaver`, `runs_meta`, `list_runs`, `get_run`, or `trigger_scheduled`.
- [x] `scheduler.py`, `telegram_bot.py`, `api/app.py`, `studio.py`, and `email_job_watch/` contain no `runtime_config`, `model_overrides`, `prompt_overrides`, or `trigger_overrides` references.
- [x] `GET /api/runs` and `GET /api/runs/{thread_id}` return `404`.
- [x] `POST /api/webhooks/email_job_watch` validates `Settings.webhook_secret` when configured and `_redact_secrets` redacts it.
- [x] `ruff check personal_agent tests`, `pytest -v`, and `studio` export check pass in Docker.

## 6. Verification Plan
```bash
wc -l personal_agent/runner.py
docker compose run --rm app ruff check personal_agent tests
docker compose run --rm app pytest -v
docker compose run --rm studio python -c "import json, personal_agent.studio as s; cfg = json.load(open('langgraph.json')); assert list(cfg['graphs']) == ['email_job_watch']; assert s.email_job_watch_graph is not None; print('OK')"
```
Verified on 2026-12-27:
- `personal_agent/runner.py`: 306 → 122 lines (`personal_agent/config/runtime.py` 303 lines deleted; `studio.py` 20 lines; `scheduler.py` 133 lines; `api/app.py` 137 lines)
- Stale-reference grep across `personal_agent/`, `tests/`, `config/`, `.env.example`: clean
- `ruff check personal_agent tests`: `All checks passed!`
- `pytest -v`: `24 passed in 2.38s`
- `studio` export & `langgraph.json` check: `OK`

## 7. Skill Evolution Checklist
- [x] Reviewed whether this change alters the reusable standard in `skills/LangGraph-init/SKILL.md` (updated to v1.11.0)
- [x] Updated `AGENTS.md` repository map if folders or rules changed

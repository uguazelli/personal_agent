# Spec 003: Telegram Entry Point & Write-Only Settings UI

- **Status:** `implemented`
- **Date:** 2026-12-24
- **Skill Impact:** `update skills/LangGraph-init/SKILL.md` (`v1.4.0` — document optional `channels/` entry-point pattern, `data/runtime_config.json` write-only Settings UI rule, and secret-safe `GET /api/settings` contract)

---

## 1. Context & Problem
Right now the only way to interact with the Personal Agent or approve HITL drafts is through the local web dashboard (`http://127.0.0.1:8000`). We want:
1. **Telegram as a mobile single point of communication** — chat on demand, receive scheduled morning/EOD drafts proactively, and approve/reject HITL interrupts with inline buttons from your phone.
2. **A write-only Settings tab in the web UI** — configure `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_USER_IDS`, and runtime toggles right from the dashboard without editing `.env` or rebuilding Docker.

---

## 2. Goals
1. Add a thin Telegram long-polling bot (`personal_agent/telegram_bot.py`) sharing the existing `AgentRunner` and SQLite checkpointer (zero changes to any LangGraph graph or tool).
2. Enforce strict access control via `TELEGRAM_ALLOWED_USER_IDS` — ignore/reject messages and button taps from any unlisted user ID.
3. Deliver HITL approvals (`email_jobs_approval`, `jira_worklog_approval`) to Telegram with inline **Approve** / **Reject** buttons mapped safely to `runner.resume_run(thread_id, decision)`.
4. Push scheduled runs (`email_jobs_morning`, `jira_hours_eod`) proactively to allowed Telegram chat(s) when the bot is enabled.
5. Add a persistent, gitignored `data/runtime_config.json` store (`personal_agent/config/runtime.py`) that overrides `.env` defaults without ever committing or leaking secrets.
6. Add `GET /api/settings` (non-secret values + **booleans only** for secrets) and `PUT /api/settings` (validates, saves, and hot-starts/stops/restarts the Telegram bot in place), plus a clean **Settings** tab in `personal_agent/api/static/index.html`.
7. Keep everything testable deterministically in Docker with mocked Telegram calls (zero network calls in `pytest`).

---

## 3. Non-Goals
- Public webhook hosting / ngrok setup (long polling works natively inside Docker Compose).
- Full inline text editing inside Telegram for v1 (v1 supports **Approve All / Reject All** on Telegram; detailed row/draft editing stays in the web dashboard, and reply-to-edit can be added later if desired).
- Multi-user authentication for the web dashboard (assumes local `127.0.0.1:8000` single-user access).
- Exposing raw API keys or bot tokens in any `GET` response, log, or UI field.

---

## 4. Proposed Design

### Files to Add / Update
```text
personal_agent/
├── config/
│   ├── settings.py         # Add telegram_bot_token, telegram_allowed_user_ids,
│   │                       # telegram_enabled, runtime_config_path defaults
│   └── runtime.py          # [NEW] RuntimeConfigStore (data/runtime_config.json)
├── telegram_bot.py         # [NEW] Single-file Telegram long-polling adapter (1 file)
├── scheduler.py            # Optional callback hook to notify Telegram after scheduled runs
└── api/
    ├── app.py              # Add GET /api/settings, PUT /api/settings, bot status & hot-reload
    └── static/index.html   # Add Settings tab (write-only token input, allowed IDs, status badge)
```

*(Note: `pyproject.toml` adds `python-telegram-bot>=21.0` — triggering a Docker rebuild via `docker compose build` / `--watch`. `.env.example` documents `TELEGRAM_ENABLED`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_USER_IDS`, and `RUNTIME_CONFIG_PATH`.)*

### 4.1 Runtime Config Store (`personal_agent/config/runtime.py`)
- Persists to `data/runtime_config.json` inside the `agent_data` Docker volume (atomic write, matching `MockStore`).
- Precedence: value saved in `data/runtime_config.json` overrides `.env`; unset fields fall back to `.env`.
- Helper methods:
  - `load()` → raw dict of overrides
  - `resolve(settings: Settings)` → effective runtime config dataclass (`telegram_enabled`, `telegram_bot_token`, `telegram_allowed_user_ids`, `openrouter_api_key`, `scheduler_enabled`, `timezone`)
  - `update(patch: dict)` → validates, writes atomically; blank string on a secret field keeps the existing secret, explicit `clear_<secret>: true` clears it.
  - `public_view(settings: Settings)` → returns **only** non-secret fields + booleans (`telegram_bot_token_configured`, `openrouter_api_key_configured`).

### 4.2 Telegram Adapter (`personal_agent/telegram_bot.py`)
- Runs `python-telegram-bot` `Application` in **polling mode** inside FastAPI's asyncio event loop (no extra container needed).
- `TelegramBotService(runner, config_provider)`:
  - `start()`, `stop()`, `restart()`, `status()` (`enabled`, `running`, `configured`, `allowed_user_count`, `last_error`)
  - **Allowlist check**: every message and callback checks `effective_user.id in allowed_user_ids`; empty allowlist refuses all traffic with a warning log (fail-closed!).
  - **Commands**:
    - `/start`, `/help` — quick command summary + your chat ID (handy for setup)
    - `/emails` — runs `runner.trigger_scheduled("email_jobs")`
    - `/jira` — runs `runner.trigger_scheduled("jira_hours")`
    - `/pending` — lists paused `waiting_approval` runs with inline buttons
    - Any plain text — runs `runner.start_run(text, thread_id=new_thread, source="telegram")`
  - **HITL Approval Cards**:
    - Formats `email_jobs_approval` / `jira_worklog_approval` summary + any guardrail warnings (stays within Telegram's 4096-char limit).
    - Inline keyboard buttons use short opaque callback tokens (mapped to `thread_id` in memory + fallback lookup via `runner.get_run`) to respect Telegram's 64-byte `callback_data` limit:
      - `approve:<short_id>` → `runner.resume_run(thread_id, {"approved": True})`
      - `reject:<short_id>` → `runner.resume_run(thread_id, {"approved": False})`
    - Updates the message after decision so the same button cannot be tapped twice.
  - **Scheduled notifications**: `notify_run(run_dict)` pushes any newly paused approval card to all IDs in `allowed_user_ids`.

### 4.3 API & Settings UI
- `GET /api/settings` → returns `public_view()` + `telegram_status`.
- `PUT /api/settings` → accepts:
  ```json
  {
    "telegram_enabled": true,
    "telegram_bot_token": "optional-new-token",
    "clear_telegram_bot_token": false,
    "telegram_allowed_user_ids": "123456789,987654321",
    "scheduler_enabled": false,
    "timezone": "America/Sao_Paulo"
  }
  ```
  Saves to `data/runtime_config.json`, hot-reloads the Telegram bot (and scheduler if changed), and returns the updated public view + status (**never** the raw token).
- Dashboard UI adds a **Settings** tab next to **Runs & Trace / Model Routing / Mock State & Log** with:
  - Live Telegram status badge (`running`, `stopped`, `disabled`, `missing token / allowlist`)
  - Write-only password field for `TELEGRAM_BOT_TOKEN` (placeholder shows "Saved — leave blank to keep" when configured) + optional Clear button
  - Comma-separated `TELEGRAM_ALLOWED_USER_IDS` input
  - `telegram_enabled` and `scheduler_enabled` toggles + `timezone` input + Save button

---

## 5. Acceptance Criteria
- [x] `python-telegram-bot>=21.0` added to `pyproject.toml` and `uv.lock` rebuilt inside Docker (`v22.8`).
- [x] `RuntimeConfigStore` stores UI overrides in `data/runtime_config.json`, falls back to `.env`, and never returns secrets from `public_view()`.
- [x] `GET /api/settings` never contains `telegram_bot_token` or `openrouter_api_key` values (booleans only).
- [x] `PUT /api/settings` persists changes, preserves existing secret when left blank, clears when requested, and triggers bot start/stop cleanly.
- [x] `TelegramBotService` fails closed when `allowed_user_ids` is empty and rejects unauthorized user IDs.
- [x] Authorized Telegram messages invoke `AgentRunner.start_run(..., source="telegram")`, and inline **Approve / Reject** buttons invoke `AgentRunner.resume_run(...)`.
- [x] Scheduled runs push approval cards to allowed Telegram users when the bot is running.
- [x] Dashboard UI includes a working **Settings** tab with status badge, write-only token field, allowed IDs, and Save.
- [x] Deterministic pytest suite covers `RuntimeConfigStore`, `/api/settings` secret safety, allowlist enforcement, message handling, and inline button approve/reject callbacks (no network calls).
- [x] `docker compose build`, `ruff check personal_agent tests`, and `pytest -v` all pass with zero warnings.
- [x] Host workspace stays free of `.venv`, `.pytest_cache`, `.ruff_cache`, `data/`, and `__pycache__`.

---

## 6. Verification Results
- `uv lock` (inside Docker) → resolved 84 packages, added `python-telegram-bot v22.8`
- `docker compose build` → `Image personalagent-app Built 17.2s` (exit 0)
- `docker compose run --rm app ruff check personal_agent tests` → `All checks passed!` (exit 0)
- `docker compose run --rm app pytest -v` → `32 passed in 3.17s` (zero warnings, exit 0)
- Host workspace check → `HOST_CLEAN` (zero `.venv`, `.pytest_cache`, `.ruff_cache`, `data/`, or `__pycache__`)

---

## 7. Skill Evolution Checklist
- [x] Updated `skills/LangGraph-init/SKILL.md` to `v1.4.0` (single-file channel adapter pattern, `data/runtime_config.json` write-only Settings UI convention, fail-closed allowlist)
- [x] Updated `AGENTS.md` repository map (`config/runtime.py`, `telegram_bot.py`)

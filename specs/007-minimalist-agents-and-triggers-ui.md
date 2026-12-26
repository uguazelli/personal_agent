# Spec 007: Minimalist Agents & Triggers UI

- **Status:** `implemented`
- **Date:** 2026-12-25
- **Skill Impact:** `update skills/LangGraph-init/SKILL.md (add agents_registry.py and Agents/Triggers/Webhook UI conventions)`

## 1. Context & Problem
The dashboard UI feels confusing and disconnected from the backend:
1. Quick Trigger buttons sit in both the sidebar and the Approvals empty state and fire `POST /api/trigger/{task}` immediately on click with no confirmation.
2. Configuration is split awkwardly between **Models & Schedule** (API key status + role routing + read-only cron table) and **Settings** (API key inputs + scheduler toggle/timezone).
3. Agent prompts/instructions live only inside Python graph files, so users cannot inspect or edit what each agent is told or which tools it has.
4. `safe_model_label()` in graph nodes ignores `model_overrides`, causing execution traces to display the default `config/models.yaml` model name even after changing a model in the UI.
5. Scheduler jobs are hardcoded in `scheduler.py`, with no API or UI to edit cron expressions, enable/disable individual triggers, or invoke via webhook.

## 2. Goals
- Simplify navigation to: **Chat**, **Approvals**, **Runs**, **Agents**, **Triggers**, **Settings**.
- Remove all Quick Trigger buttons from the sidebar and Approvals empty state.
- Replace Chat empty-state starter cards with a minimal clean empty state.
- Provide an **Agents** view showing each agent's editable prompt/instructions (with reset-to-default), bound tools, and inline model selector.
- Provide a **Triggers** view showing:
  - Editable **Scheduled Triggers** (global enable + timezone, per-trigger enable checkbox, 5-field cron expression, next run time, and a confirmed "Run now" link).
  - **Webhook Triggers** (`POST /api/webhooks/{task}` with optional write-only `webhook_secret` checked via `X-Webhook-Token`).
- Fix `safe_model_label()` in `supervisor.py`, `email_jobs/nodes.py`, and `jira/nodes.py` to reflect active `model_overrides`.

## 3. Non-Goals
- No third-party frontend frameworks or build steps (keep zero-build vanilla HTML/CSS/JS).
- No dynamic creation/deletion of arbitrary LangGraph subgraphs from the UI.
- No exposure of raw API keys, Telegram tokens, or webhook secrets in any API response or UI view.

## 4. Proposed Design
- **`personal_agent/agents_registry.py`**: Single source of truth for agent metadata (`supervisor`, `direct_chat`, `email_jobs`, `jira_hours`), default prompt constants, role mappings, and `resolve_prompt()` helper.
- **`personal_agent/config/runtime.py`**: Persist optional `prompt_overrides`, `trigger_overrides`, and write-only `webhook_secret` in `data/runtime_config.json`.
- **`personal_agent/scheduler.py`**: Use standard 5-field cron strings with `CronTrigger.from_crontab()`, supporting per-trigger `enabled` and `cron` overrides validated on update.
- **`personal_agent/api/app.py`**: Add `GET /api/agents`, `PUT /api/agents/{agent_id}`, `POST /api/agents/{agent_id}/reset`, `GET /api/triggers`, `PUT /api/triggers`, and `POST /api/webhooks/{task}` while keeping existing endpoints compatible.
- **`personal_agent/api/static/{index.html,styles.css,app.js}`**: Remove Quick Triggers, simplify Chat empty state, replace `#view-models` with `#view-agents` and `#view-triggers`.

## 5. Acceptance Criteria
- [x] Sidebar contains no Quick Triggers; Approvals empty state contains no trigger buttons.
- [x] Chat empty state is clean and minimalist (no starter cards).
- [x] **Agents** view lists all 4 agents with bound tools, editable prompts (with reset), and inline model selectors.
- [x] Changing a model in the Agents view updates both the LLM used and the model label recorded in execution traces.
- [x] **Triggers** view lets users toggle and edit 5-field cron schedules (with validation returning HTTP 400 for invalid cron), see webhook endpoint details, and manually run a trigger only after confirmation.
- [x] `POST /api/webhooks/{task}` accepts requests when no webhook secret is set, and requires matching `X-Webhook-Token` (fail-closed, constant-time compare) when a secret is configured.
- [x] All Docker `ruff check` and `pytest -v` checks pass with zero secret leakage.

## 6. Verification Plan
```bash
docker compose run --rm app ruff check personal_agent tests
docker compose run --rm app pytest -v
```
**Results (2026-12-25):**
- `ruff check personal_agent tests` → `All checks passed!`
- `pytest -v` → `33 passed in 12.47s`

## 7. Skill Evolution Checklist
- [x] Reviewed whether this change alters the reusable standard in `skills/LangGraph-init/SKILL.md`
- [x] Updated `AGENTS.md` repository map if folders or rules changed

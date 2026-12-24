# Spec 005: Models & Providers Configuration UI

- **Status:** `implemented`
- **Date:** 2026-12-24
- **Skill Impact:** `none` (reuses the existing `data/runtime_config.json` write-only Settings UI convention established in Spec 003 / `LangGraph-init v1.4.0`–`v1.5.0`)

---

## 1. Context & Problem
Currently the **Models & Mock** view only displays `config/models.yaml` as read-only, and **Settings** manages Telegram and Scheduler but does not expose LLM provider credentials (`OPENROUTER_API_KEY`, `OPENAI_API_KEY`, `GOOGLE_API_KEY`, `ANTHROPIC_API_KEY`, `OLLAMA_BASE_URL`) or per-role model overrides.

To make experimenting with different models per agent role effortless (a core learning goal of this project), we want to configure both **providers** and **per-role model routing** directly in the UI — saved to `data/runtime_config.json` so `git status` stays clean and changes can always be reset back to `config/models.yaml`.

---

## 2. Goals
1. Extend `RuntimeConfigStore` (`personal_agent/config/runtime.py`) to persist:
   - Write-only provider credentials (`openrouter_api_key`, `openai_api_key`, `google_api_key`, `anthropic_api_key`) + `ollama_base_url`.
   - Per-role model routing overrides (`model_overrides`: `{role: {provider, model, temperature, max_tokens}}`).
2. Ensure every LLM call in `AgentRunner` / `get_llm(role)` and `safe_model_label()` uses the **effective** runtime settings (merged `.env` + `data/runtime_config.json`) and effective role configs (merged `config/models.yaml` + `model_overrides`).
3. Add clean API endpoints:
   - `GET /api/settings` & `PUT /api/settings` — add write-only provider key fields (`clear_<key>` supported) and `ollama_base_url`, returning **booleans only** for secrets.
   - `PUT /api/models` — validate and save per-role model overrides into `data/runtime_config.json`.
   - `POST /api/models/reset` — clear `model_overrides` so routing reverts cleanly to `config/models.yaml`.
4. Update the Workspace UI (`index.html`, `styles.css`, `app.js`):
   - **Settings → LLM Providers card**: write-only password inputs + Clear buttons for OpenRouter, OpenAI, Google Gemini, Anthropic, plus `OLLAMA_BASE_URL`.
   - **Models & Mock → Active Role Routing editor**: editable rows (`provider` select, `model` input, `temperature`, `max_tokens`), **Save Routing**, **Reset to `models.yaml`**, and subtle `Overridden` badge per modified role.

---

## 3. Non-Goals
- Overwriting `config/models.yaml` on disk from the UI (keep git-tracked YAML clean as the default baseline).
- Adding/deleting custom roles dynamically (edit the 5 existing roles: `supervisor`, `triage`, `writer`, `jira_planner`, `chat`).
- Auto-fetching live model catalogs from OpenRouter API (users can enter any model ID freely).
- Exposing any API key value in `GET` responses, error messages, logs, or UI inputs.

---

## 4. Proposed Design

### Files to Modify
- `personal_agent/config/runtime.py`
  - Add `openai_api_key`, `google_api_key`, `anthropic_api_key`, `ollama_base_url`, and `model_overrides` to `EffectiveRuntimeConfig`, `resolve()`, `update()`, and `public_view()`.
  - Add `reset_model_overrides()` helper.
- `personal_agent/config/models.py`
  - Add optional `overrides: dict[str, RoleModelConfig] | None = None` support (or `effective_model_configs(settings, runtime_store)` helper) so `get_llm()` and `get_model_label()` honor UI overrides without touching `config/models.yaml`.
- `personal_agent/runner.py`
  - Resolve effective `Settings` (with UI provider keys) and effective model overrides per run when calling `get_llm(role)` (no restart required after saving a key or switching a model!).
- `personal_agent/api/app.py`
  - Extend `SettingsUpdateRequest` + `/api/settings` with provider keys & `ollama_base_url`.
  - Update `GET /api/models` to return merged effective role configs plus `overridden_roles: list[str]` and `api_keys_configured` reflecting effective (`.env` + UI) values.
  - Add `PUT /api/models` (validates against `RoleModelConfig` & `SUPPORTED_PROVIDERS`, saves to `data/runtime_config.json`) and `POST /api/models/reset`.
- `personal_agent/api/static/index.html`, `styles.css`, `app.js`
  - Add **LLM Providers** card to **Settings**.
  - Upgrade **Active Role Routing** table in **Models & Mock** into an inline editor with Provider dropdown, Model input, Temperature, Max Tokens, Save Routing, and Reset to `models.yaml`.
- `tests/test_models_and_providers_ui.py` [NEW]
  - Deterministic unit & API tests for provider key persistence (never leaked), `PUT /api/models` validation (rejects invalid provider/empty model/bad role), `POST /api/models/reset`, and effective `get_llm()` / `AgentRunner` override resolution.

---

## 5. Acceptance Criteria
- [x] `GET /api/settings` and `GET /api/models` never return raw provider API keys (booleans only).
- [x] Saving a provider key via `PUT /api/settings` persists in `data/runtime_config.json`, preserves existing keys when left blank, and clears with `clear_<key>: true`.
- [x] `PUT /api/models` validates provider & role schemas (HTTP 400 on invalid provider or bad fields) and saves overrides without modifying `config/models.yaml`.
- [x] `POST /api/models/reset` clears all UI model overrides and restores `config/models.yaml` defaults.
- [x] Live runs pick up new provider keys and model overrides immediately without restarting Docker.
- [x] Dashboard UI renders the **LLM Providers** card in Settings and editable **Active Role Routing** table in Models & Mock cleanly in both Light and Dark themes.
- [x] `docker compose run --rm app ruff check personal_agent tests` and `docker compose run --rm app pytest -v` pass with zero warnings.
- [x] Host workspace stays free of `.venv`, `.pytest_cache`, `.ruff_cache`, `data/`, and `__pycache__`.

---

## 6. Verification Results
- `docker compose run --rm app ruff check personal_agent tests` → `All checks passed!` (exit 0)
- `docker compose run --rm app pytest -v` → `34 passed in 11.63s` (zero warnings, exit 0)
- `node --check personal_agent/api/static/app.js` → `JS_SYNTAX_OK`
- Host workspace check → `HOST_CLEAN` (zero `.venv`, `.pytest_cache`, `.ruff_cache`, `data/`, or `__pycache__`)

---

## 7. Skill Evolution Checklist
- [x] Reviewed whether this change alters the reusable standard in `skills/LangGraph-init/SKILL.md` (`none` — extends existing write-only `runtime_config.json` pattern)
- [x] No folder layout changes required in `AGENTS.md`

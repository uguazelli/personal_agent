# Spec 006: Remove Mock Data from Backend and Frontend

- **Status:** `implemented`
- **Date:** 2026-12-25
- **Skill Impact:** `update skills/LangGraph-init/SKILL.md` (remove `MockStore` / `mock_state.json` / `/api/mock-state` conventions and document test-only fakes under `tests/` + direct `Protocol` injection into `AgentRunner`)

## 1. Context & Problem
Up to Spec 005, Personal Agent used a JSON-backed mock layer (`personal_agent/integrations/mock.py`, `data/mock_state.json`, `/api/mock-state`, and the **Models & Mock** dashboard view) so all workflows could run locally without external credentials.

We are now transitioning to real integrations (Gmail, job sources, Jira). Leaving mock seed data, `MockStore`, and mock UI panels in production code creates confusion between simulated state and real data, and keeps dead scaffolding around that real adapters should replace.

## 2. Goals
- Remove `MockStore`, seed data, and `Mock*Client` classes from `personal_agent/`.
- Remove `mock_state_path` / `MOCK_STATE_PATH` from `Settings` and `.env.example` documentation references.
- Remove `/api/mock-state` and `/api/mock-state/reset` endpoints from the FastAPI app.
- Remove all mock data UI from the frontend (`Models & Mock` -> `Models & Schedule`, remove `Reset mock data`, `Mock State Summary`, `Action Log`, and `State Inspector` panels and `loadMockState()` JS logic).
- Inject `EmailClient`, `JobsClient`, and `JiraClient` directly into `AgentRunner` via its constructor so upcoming real adapters plug in cleanly behind the existing `@runtime_checkable` `Protocol`s in `personal_agent/integrations/base.py`.
- Move deterministic in-memory fake adapters strictly into `tests/` so `pytest` stays fast, offline, and deterministic with zero network calls.
- Keep `docs/` and `skills/LangGraph-init/SKILL.md` accurate after the removal.

## 3. Non-Goals
- Implementing real Gmail, job board, or Jira Cloud API clients (will be done in separate follow-up specs).
- Changing LangGraph subgraph logic, HITL `interrupt()` payloads, SQLite checkpointing, or APScheduler behavior.
- Removing OpenRouter/provider API key routing or Settings UI.
- Deleting existing `data/checkpoints.db` or `data/runtime_config.json` user data.

## 4. Proposed Design

### 4.1 Integrations (`personal_agent/integrations/`)
- Delete `personal_agent/integrations/mock.py`.
- Keep `personal_agent/integrations/base.py` unchanged (`EmailClient`, `JobsClient`, `JiraClient` `@runtime_checkable` `Protocol`s and Pydantic domain models).
- Add a lightweight `personal_agent/integrations/unconfigured.py` (or default behavior — **TBD with user**) providing `UnconfiguredEmailClient`, `UnconfiguredJobsClient`, and `UnconfiguredJiraClient` that implement the protocols cleanly until real adapters are wired in:
  - Read methods either return `[]` or raise `IntegrationNotConfiguredError` (to align with user).
  - Write methods raise `IntegrationNotConfiguredError("<service> is not configured yet.")`.
- Update `personal_agent/integrations/__init__.py` to stop exporting `Mock*` symbols and `get_mock_clients`.

### 4.2 Config & Runtime (`personal_agent/config/`, `personal_agent/runner.py`)
- Remove `mock_state_path: str = "data/mock_state.json"` from `Settings` in `personal_agent/config/settings.py`.
- Update `AgentRunner.__init__` in `personal_agent/runner.py`:
  - Remove `mock_store` parameter and `self.mock_store` attribute.
  - Accept optional `email_client: EmailClient | None = None`, `jobs_client: JobsClient | None = None`, `jira_client: JiraClient | None = None`.
  - Default each missing client to its `Unconfigured*Client` implementation (until real adapters are added in follow-up specs).
  - Pass those clients directly to `build_supervisor_graph(...)`.

### 4.3 Backend API (`personal_agent/api/app.py`)
- Remove `mock_store` parameter from `create_app(...)` and `api.state.mock_store`.
- Remove `GET /api/mock-state` and `POST /api/mock-state/reset`.
- Keep all other endpoints unchanged (`/api/models`, `/api/runs`, `/api/chat`, `/api/settings`, etc.).
- Update module docstring to drop "and mock state".

### 4.4 Frontend Dashboard (`personal_agent/api/static/`)
- In `personal_agent/api/static/index.html`:
  - Rename navigation label `Models & Mock` -> `Models & Schedule`.
  - Rename view heading `Models & Mock` -> `Models & Schedule` and update subtitle to remove "sandbox state".
  - Rename button ID `btnRefreshModelsMock` -> `btnRefreshModels`.
  - Remove `btnResetMock` ("Reset mock data").
  - Remove the **Mock State Summary**, **Action Log**, and **State Inspector** panels (`#mockStats`, `#actionLogList`, `#mockDetails`).
- In `personal_agent/api/static/app.js`:
  - Delete `loadMockState()` and all calls to it (on init, chat submit, run action, approve/resume, and refresh).
  - Remove the `btnResetMock` event listener.
  - Update `btnRefreshModelsMock` -> `btnRefreshModels` to call only `loadModelsAndScheduler()`.

### 4.5 Tests (`tests/`)
- Add `tests/fakes.py` with minimal in-memory fake implementations of `EmailClient`, `JobsClient`, and `JiraClient` (plus an action log list for assertions) strictly for pytest.
- Delete `tests/test_mock_integrations.py` (or replace with a small protocol-conformance test against `Unconfigured*Client` and `tests/fakes.py`).
- Update `tests/test_api.py`, `tests/test_graphs.py`, `tests/test_tools.py`, `tests/test_telegram_and_settings.py`, and `tests/test_models_and_providers_ui.py` to stop importing `MockStore` / `mock_state_path` and instead inject fakes from `tests/fakes.py`.
- Assert in `tests/test_api.py` that `/api/mock-state` and `/api/mock-state/reset` are no longer exposed (`404`).

### 4.6 Docs, `AGENTS.md`, and `skills/LangGraph-init/SKILL.md`
- Update `docs/integrations.md` and `docs/LEARNING_GUIDE.md` to reflect real `Protocol` injection without `MockStore`.
- Update `AGENTS.md` repository map and `skills/LangGraph-init/SKILL.md` (+ Changelog) in the same commit as implementation.

### 4.7 Resolved Decisions
1. **Unconfigured integration behavior:** Approved — `Unconfigured*Client` read methods return `[]` quietly; write methods raise `IntegrationNotConfiguredError`.
2. **UI Action Log:** Removed completely along with the mock UI panels.
3. **Existing `data/mock_state.json`:** Ignored; no runtime migration needed.

## 5. Acceptance Criteria
- [x] `personal_agent/integrations/mock.py` is deleted and no module in `personal_agent/` imports `MockStore`, `MockEmailClient`, `MockJobsClient`, `MockJiraClient`, or `mock_state_path`.
- [x] `GET /api/mock-state` and `POST /api/mock-state/reset` are removed (return `404`).
- [x] `Models & Schedule` view has no mock stats, no mock reset button, no mock action log, and no raw mock state inspector.
- [x] `AgentRunner` accepts `email_client`, `jobs_client`, and `jira_client` directly via its constructor.
- [x] `pytest` runs cleanly offline using `tests/fakes.py` with zero network calls or API keys.
- [x] `docker compose run --rm app ruff check personal_agent tests` passes with zero errors.
- [x] `docker compose run --rm app pytest -v` passes.
- [x] `docs/`, `AGENTS.md`, and `skills/LangGraph-init/SKILL.md` are updated.

## 6. Verification Plan
```bash
docker compose run --rm app ruff check personal_agent tests
docker compose run --rm app pytest -v
```
Manual smoke check:
- Open the dashboard and verify the nav says `Models & Schedule`, no mock panels or reset button appear, and refreshing triggers no `/api/mock-state` requests in the browser network tab.

### Verification Results
- `docker compose run --rm app ruff check personal_agent tests` -> `All checks passed!`
- `docker compose run --rm app pytest -v` -> `30 passed in 16.22s`

## 7. Skill Evolution Checklist
- [x] Reviewed whether this change alters the reusable standard in `skills/LangGraph-init/SKILL.md`
- [x] Updated `AGENTS.md` repository map if folders or rules changed

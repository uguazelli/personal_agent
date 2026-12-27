# Spec 008: Replace Custom Web UI with LangGraph Studio & Agent Chat UI

- **Status:** `implemented`
- **Date:** 2026-12-26
- **Skill Impact:** `update skills/LangGraph-init/SKILL.md (replace static dashboard pattern with langgraph.json + langgraph dev service)`

## 1. Context & Problem
Maintaining the custom zero-build web UI in `personal_agent/api/static/` (~125 KB of HTML/CSS/JS across `index.html`, `styles.css`, and `app.js`) means reinventing chat streaming, thread history, run tracing, and HITL `interrupt()` inspection that LangGraph already provides out of the box via:
- **LangGraph Studio** (`smith.langchain.com/studio` — free for local dev)
- **Agent Chat UI** (`langchain-ai/agent-chat-ui` — open-source, free, no LangSmith account required)

Both connect directly to a local `langgraph dev` server (from `langgraph-cli[inmem]`) running inside Docker on port `2024`.

## 2. Goals
- Expose the existing supervisor graph (and optionally the `email_jobs` and `jira` subgraphs) via a root `langgraph.json` and a minimal `personal_agent/studio.py` entrypoint.
- Run `langgraph dev` inside Docker Compose on port `2024` (respecting the Docker-only workflow).
- Remove the custom static frontend (`personal_agent/api/static/`) and its HTML/static serving routes from `personal_agent/api/app.py`.
- Keep the backend FastAPI JSON API, APScheduler cron jobs, and optional Telegram bot intact (or explicitly confirm any endpoints to remove during alignment).
- Update `docs/` and `AGENTS.md` to explain how to connect LangGraph Studio and Agent Chat UI to `http://127.0.0.1:2024`.

## 3. Non-Goals
- Hosting/deploying to LangChain's paid LangGraph Platform / Cloud.
- Replacing `AgentRunner`, `AsyncSqliteSaver`, or the HITL `interrupt()` graph logic itself.
- Rebuilding Triggers/Settings admin screens inside a separate React/Next.js app (those stay manageable via API, `config/*.yaml`, `.env`, or Telegram).
- Changing integration `Protocol`s or LLM routing rules.

## 4. Proposed Design

### 4.1 New files
- `langgraph.json` at repository root:
  ```json
  {
    "dependencies": ["."],
    "graphs": {
      "supervisor": "./personal_agent/studio.py:graph",
      "email_jobs": "./personal_agent/studio.py:email_jobs_graph",
      "jira": "./personal_agent/studio.py:jira_graph"
    },
    "env": ".env"
  }
  ```
- `personal_agent/studio.py` — thin module that builds `supervisor`, `email_jobs_graph`, and `jira_graph` **without** passing a custom checkpointer (because `langgraph dev` supplies and manages its own persistence/interrupt runtime) and wires `RuntimeConfigStore` + default adapters so the graphs reflect live model/prompt overrides.

### 4.2 Dependencies & Docker
- Add `langgraph-cli[inmem]` to `pyproject.toml` (`dev` dependency group or main dependency — **confirm in alignment**).
- Add a `studio` service in `docker-compose.yml` running:
  ```yaml
  command: ["langgraph", "dev", "--host", "0.0.0.0", "--port", "2024", "--no-browser"]
  ports:
    - "2024:2024"
  ```
- Keep the existing `app` service on port `8000` for the JSON API, APScheduler cron triggers, and Telegram bot webhook/polling.

### 4.3 Removed / Updated files
- Remove `personal_agent/api/static/` (`index.html`, `styles.css`, `app.js`, `favicon.svg`).
- In `personal_agent/api/app.py`, remove `StaticFiles` mount and `GET /` serving `index.html`; replace `GET /` with a lightweight JSON status/discovery response (pointing to `/docs` and the Studio URL).
- Update UI-specific tests in `tests/test_api.py`, `tests/test_models_and_providers_ui.py`, `tests/test_agents_and_triggers.py`, and `tests/test_telegram_and_settings.py` that assert against HTML/static routes (keep all API endpoint tests intact).

### 4.4 Trade-offs / Open Questions for Alignment
1. **Triggers, Settings, & API keys:** LangGraph Studio and Agent Chat UI do **not** have built-in Settings or Cron Trigger screens. Confirm you're okay managing those via `config/*.yaml` / `.env` / FastAPI `/docs` / Telegram (or keeping the FastAPI JSON endpoints for them).
2. **Which UI as primary:** Should docs/defaults highlight **LangGraph Studio** (visual debugger, requires free LangSmith login) or **Agent Chat UI** (chat-first, no account required), or both?
3. **Subgraphs in `langgraph.json`:** Expose only `supervisor`, or also `email_jobs` and `jira` individually for focused debugging?
4. **Dependency placement:** Put `langgraph-cli[inmem]` in `[dependency-groups] dev` (already installed in the Dockerfile via `uv sync --frozen --dev`).
5. **FastAPI `app.py`:** Keep `app` service running for scheduler + JSON API + Telegram, or strip out UI-only endpoints too?

## 5. Acceptance Criteria
- [x] `langgraph.json` and `personal_agent/studio.py` exist and expose valid compiled graphs without custom checkpointers.
- [x] `docker compose up studio` starts `langgraph dev` on `http://127.0.0.1:2024` and responds on `/ok` or `/docs`.
- [x] LangGraph Studio / Agent Chat UI can connect to `http://127.0.0.1:2024` (all 3 graphs `supervisor`, `email_jobs`, and `jira` registered via `/assistants/search`).
- [x] `personal_agent/api/static/` is removed and `GET /` no longer serves the custom HTML dashboard.
- [x] `docker compose run --rm app ruff check personal_agent tests` passes.
- [x] `docker compose run --rm app pytest -v` passes.
- [x] `AGENTS.md`, `skills/LangGraph-init/SKILL.md`, and `README.md` reflect the new layout.

## 6. Verification Results
- `uv lock` (in `ghcr.io/astral-sh/uv:python3.11-bookworm-slim`) — succeeded (`langgraph-cli==0.5.2`, `langgraph-api==0.20.7`).
- `docker compose build` — both `personalagent-app` and `personalagent-studio` built cleanly.
- `docker compose run --rm app ruff check personal_agent tests` — `All checks passed!`
- `docker compose run --rm app pytest -v` — `33 passed in 10.45s`.
- `docker compose up -d studio` + `curl -fsS http://127.0.0.1:2024/ok` — `{"ok":true,"services":{"database":"skipped","core_api":"healthy"}}`, all 3 graphs (`supervisor`, `email_jobs`, `jira`) loaded.

## 7. Skill Evolution Checklist
- [x] Reviewed whether this change alters the reusable standard in `skills/LangGraph-init/SKILL.md` (updated to `v1.8.0`)
- [x] Updated `AGENTS.md` repository map and rules

# AGENTS.md — Personal Agent

Instructions for AI coding agents working in this repository.

## Project Purpose
A focused **LangGraph Email Job Opportunity Watcher** built primarily for **learning agent architecture**:
- Read-only IMAP inbox scanning (`ImapEmailClient` behind the `EmailClient` `Protocol`)
- SQLite `notified_emails` deduplication inside graph nodes (stdlib `sqlite3`)
- Multi-model routing via **OpenRouter** (role-based config in `config/models.yaml`)
- Scheduled 3x/day runs via APScheduler (`0 7,11,16 * * *`)
- Silent-when-empty **Telegram** HTML alerts (`/scan_job_emails` + fail-closed allowlist)
- FastAPI JSON API & LangGraph Studio UI on port `2024`

## Non-Negotiable Rules

### 1. Docker-Only Workflow (Zero Local Installs)
Do **not** create `.venv`, install Python packages on the host, or leave `.pytest_cache` / `.ruff_cache` / `__pycache__` in the workspace. Run everything through Docker Compose:
```bash
docker compose build
docker compose up --build --watch
docker compose run --rm app ruff check personal_agent tests
docker compose run --rm app pytest -v
```
`--watch` automatically rebuilds the image when `pyproject.toml`, `uv.lock`, or `Dockerfile` changes and restarts on `config/` changes.

### 2. Spec-Driven Development
Every new feature or structural refactor follows the spec workflow:
1. Create a feature branch (e.g., `feat/NNN-<short-slug>`).
2. Create a spec under `specs/NNN-<short-slug>.md` using [specs/TEMPLATE.md](specs/TEMPLATE.md) with `Status: draft`.
3. Align on goals, non-goals, folder/API changes, acceptance criteria, and skill impact **with the user** before implementing.
4. Implement strictly within the approved spec scope.
5. Verify in Docker (`ruff check`, `pytest -v`, and any relevant smoke check).
6. Update the spec to `Status: implemented` and record verification results.

### 3. Living Standard Skill (`LangGraph-init`)
This project maintains a reusable project-standard skill under [skills/LangGraph-init/SKILL.md](skills/LangGraph-init/SKILL.md) so new projects can bootstrap with the same architecture and conventions.

**Rule:** Whenever a change modifies any of the following, update `skills/LangGraph-init/SKILL.md` (and its Changelog section) in the **same commit**:
- Top-level or `personal_agent/` / `tests/` directory layout
- Configuration conventions (`config/`, `pyproject.toml`, `.env.example`, Pyrefly/VS Code/Dev Container setup)
- Docker / Docker Compose patterns
- LangGraph state, subgraph, HITL `interrupt()`, or checkpointer conventions
- Spec-driven development workflow or `AGENTS.md` rules

If a spec does not change the standard, explicitly write `Skill Impact: None` in the spec.

### 4. Safety & Secrets
- **Never commit secrets.** `.env` is gitignored; document new variables only in `.env.example`.
- **Never leak API keys** in API responses, logs, or UI views (only booleans like `api_keys_configured`).
- **HITL by default:** if future external write actions (email send, job application, Jira worklog submission) are added, they must pause at LangGraph `interrupt()` and execute only approved items on resume.
- Keep external adapters behind `@runtime_checkable` `Protocol` interfaces so real APIs can be swapped in without modifying graphs.

### 5. Code & Documentation Standards
- Keep LangGraph code readable and educational: every graph module should explain **which LangGraph concept it teaches** in its module docstring.
- Avoid over-engineering: keep folders flat (no folder for a single file, no empty `services/` or `crud/` boilerplate layers).
- Keep `integrations/` (low-level API/MCP clients & `Protocol`s) distinct from future `tools/` (thin reusable `@tool` factories for LLM tool-calling only).
- Use an LLM tool-calling agent loop (`bind_tools` + `ToolNode`) only when steps are unpredictable; use deterministic Python nodes when steps are predictable.
- For non-trivial graphs, keep node logic (`nodes.py`, top-level functions + `Deps` dataclass) separate from `StateGraph` wiring (`graph.py`, one screen).
- Use role-based LLM routing (`get_llm(role)` + `config/models.yaml`) instead of hardcoding model names inside nodes.
- Keep tests deterministic: inject stub/fake LLMs and `tmp_path` storage so `pytest` never makes network calls or requires API keys.
- Run `ruff check personal_agent tests` and `pytest -v` in Docker before marking work complete.

## Repository Map
- `config/` — declarative runtime config (`models.yaml` with `triage` role, `profile.yaml` with user profile & job preferences)
- `docs/` — human documentation (`LEARNING_GUIDE.md`, `integrations.md`)
- `specs/` — feature specifications (`TEMPLATE.md`, `001`–`012`)
- `skills/LangGraph-init/` — evolving project-standard skill (`SKILL.md`)
- `personal_agent/` — main Python package:
  - `state.py` — `EmailJobWatchState` schema & `operator.add` trace reducer
  - `studio.py` — `langgraph dev` entrypoint exporting `email_job_watch_graph` (referenced by `langgraph.json`)
  - `scheduler.py` — APScheduler cron job (`email_job_watch_3x`: daily 07:00, 11:00, 16:00) invoking `graph.ainvoke({})` with silent-when-empty alerts
  - `telegram_bot.py` — Telegram long-polling entry point (fail-closed allowlist, `/scan_job_emails` invoking `graph.ainvoke({})`, `/` menu registration, rich HTML job alerts)
  - `config/` — typed `.env` settings (`settings.py`), nested profile loader & OpenRouter LLM factory (`models.py`)
  - `integrations/` — read-only `EmailClient` `Protocol` & `UnconfiguredEmailClient` (`base.py`), plus `ImapEmailClient` (`imap_email.py`)
  - `graphs/email_job_watch/` — 2-file graph (`nodes.py` + `graph.py`) with inlined `JOB_WATCH_PROMPT`, self-contained stdlib `sqlite3` `notified_emails` deduplication, and direct `.with_structured_output()`
  - `api/` — FastAPI JSON API (`app.py`: discovery, trigger, scheduler status)
- `langgraph.json` — LangGraph CLI manifest exporting `email_job_watch`
- `tests/` — flat deterministic pytest suite with shared doubles in `tests/fakes.py`
- `.devcontainer/` — VS Code Dev Container attached to Docker Compose

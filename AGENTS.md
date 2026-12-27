# AGENTS.md — Personal Agent

Instructions for AI coding agents working in this repository.

## Project Purpose
A **LangGraph Personal Agent** built primarily for **learning agent architecture**, running scheduled and on-demand workflows:
- Email triage & job application drafting
- Jira daily worklog proposals
- Multi-model routing via **OpenRouter** (role-based config in `config/models.yaml`)
- **Human-in-the-Loop (HITL)** approval via LangGraph `interrupt()` before every external side effect
- FastAPI JSON API & APScheduler background runs (UI via LangGraph Studio / Agent Chat UI on port `2024`)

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
- **HITL by default:** any external write action (email send, job application, Jira worklog submission) must pause at LangGraph `interrupt()` and execute only approved items on resume.
- Keep external adapters behind `@runtime_checkable` `Protocol` interfaces so real APIs can be swapped in without modifying graphs.

### 5. Code & Documentation Standards
- Keep LangGraph code readable and educational: every graph module should explain **which LangGraph concept it teaches** in its module docstring.
- Avoid over-engineering: keep folders flat (no folder for a single file, no empty `services/` or `crud/` boilerplate layers).
- Keep `integrations/` (low-level API/MCP clients & `Protocol`s) distinct from `tools/` (thin reusable `@tool` factories for LLM tool-calling only; one file per tool domain, never wrap deterministic post-approval writes in unnecessary `@tool`s).
- Use an LLM tool-calling agent loop (`bind_tools` + `ToolNode`) only when steps are unpredictable; use deterministic Python nodes when steps are predictable.
- For non-trivial subgraphs, keep node logic (`nodes.py`, top-level functions + `Deps` dataclass) separate from `StateGraph` wiring (`graph.py`, one screen).
- Use role-based LLM routing (`get_llm(role)` + `config/models.yaml`) instead of hardcoding model names inside nodes.
- Keep tests deterministic: inject stub/fake LLMs and `tmp_path` storage so `pytest` never makes network calls or requires API keys.
- Run `ruff check personal_agent tests` and `pytest -v` in Docker before marking work complete.

## Repository Map
- `config/` — declarative runtime config (`models.yaml`, `profile.yaml`)
- `docs/` — human documentation (`LEARNING_GUIDE.md`, `integrations.md`)
- `specs/` — feature specifications (`TEMPLATE.md`, `001`–`005`)
- `skills/LangGraph-init/` — evolving project-standard skill (`SKILL.md`)
- `personal_agent/` — main Python package:
  - `state.py` — pure LangGraph state schemas & trace reducer
  - `agents_registry.py` — single source of truth for agent metadata, default prompts, and tool inspection
  - `studio.py` — `langgraph dev` entrypoint exporting compiled graphs without custom checkpointers (referenced by `langgraph.json`)
  - `runner.py` — async SQLite checkpointer & `AgentRunner`
  - `scheduler.py` — APScheduler cron jobs with editable 5-field cron overrides (plus optional notification callback)
  - `telegram_bot.py` — optional single-file Telegram long-polling entry point (fail-closed allowlist + HITL inline buttons)
  - `config/` — typed `.env` settings, `runtime.py` (`data/runtime_config.json` write-only overrides for Telegram, provider API keys, webhook secret, model routing, prompts & triggers), profile loader & multi-model LLM factory
  - `integrations/` — `Protocol` interfaces, default unconfigured adapters, and read-only `imap_email.py` (`ImapEmailClient`)
  - `tools/` — reusable `@tool` factories (`email.py`, `jira.py`, one file per tool domain)
  - `graphs/` — `supervisor.py` (with `ToolNode` read-only chat loop) and 2-file subgraphs (`email_jobs/`, `email_job_watch/`, `jira/`)
  - `api/` — FastAPI JSON API (`app.py`); interactive UI is served externally via LangGraph Studio or Agent Chat UI against `langgraph dev` on port `2024`
- `langgraph.json` — LangGraph CLI manifest exporting `supervisor`, `email_jobs`, `email_job_watch`, and `jira`
- `tests/` — flat deterministic pytest suite
- `.devcontainer/` — VS Code Dev Container attached to Docker Compose

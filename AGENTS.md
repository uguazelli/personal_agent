# AGENTS.md — Personal Agent

Instructions for AI coding agents working in this repository.

## Project Purpose
A **LangGraph Personal Agent** built primarily for **learning agent architecture**, running scheduled and on-demand workflows:
- Email triage & job application drafting
- Jira daily worklog proposals
- Multi-model routing via **OpenRouter** (role-based config in `config/models.yaml`)
- **Human-in-the-Loop (HITL)** approval via LangGraph `interrupt()` before every external side effect
- Lightweight FastAPI dashboard & APScheduler background runs

## Non-Negotiable Rules

### 1. Docker-Only Workflow (Zero Local Installs)
Do **not** create `.venv`, install Python packages on the host, or leave `.pytest_cache` / `.ruff_cache` / `__pycache__` in the workspace. Run everything through Docker Compose:
```bash
docker compose build
docker compose up --build
docker compose run --rm app ruff check src tests
docker compose run --rm app pytest -v
```
When editing `pyproject.toml`, rebuild the image (`docker compose build`) so changes take effect inside the container.

### 2. Spec-Driven Development
Every new feature or structural refactor follows the spec workflow:
1. Create a spec under `specs/NNN-<short-slug>.md` using [specs/TEMPLATE.md](specs/TEMPLATE.md) with `Status: draft`.
2. Align on goals, non-goals, folder/API changes, acceptance criteria, and skill impact **with the user** before implementing.
3. Implement strictly within the approved spec scope.
4. Verify in Docker (`ruff check`, `pytest -v`, and any relevant smoke check).
5. Update the spec to `Status: implemented` and record verification results.

### 3. Living Standard Skill (Evolves With the Repo)
This project maintains a reusable project-standard skill under `skills/agent-project-standard/` (added in Spec 001) so new projects can bootstrap with the same architecture and conventions.

**Rule:** Whenever a change modifies any of the following, update `skills/agent-project-standard/SKILL.md` in the **same commit**:
- Top-level or `src/` / `tests/` directory layout
- Configuration conventions (`config/`, `pyproject.toml`, `.env.example`, Pyrefly/VS Code/Dev Container setup)
- Docker / Docker Compose patterns
- LangGraph state, subgraph, HITL `interrupt()`, or checkpointer conventions
- Spec-driven development workflow or `AGENTS.md` rules

If a spec does not change the standard, explicitly write `Skill Impact: None` in the spec.

### 4. Safety & Secrets
- **Never commit secrets.** `.env` is gitignored; document new variables only in `.env.example`.
- **Never leak API keys** in API responses, logs, or UI views (only booleans like `api_keys_configured`).
- **HITL by default:** any external write action (email send, job application, Jira worklog submission) must pause at LangGraph `interrupt()` and execute only approved items on resume.
- Keep mock adapters behind `@runtime_checkable` `Protocol` interfaces so real APIs can be swapped in without modifying graphs.

### 5. Code & Documentation Standards
- Keep LangGraph code readable and educational: every graph module should explain **which LangGraph concept it teaches** in its module docstring.
- Use role-based LLM routing (`get_llm(role)` + `config/models.yaml`) instead of hardcoding model names inside nodes.
- Keep tests deterministic: inject stub/fake LLMs and `tmp_path` storage so `pytest` never makes network calls or requires API keys.
- Run `ruff check src tests` and `pytest -v` in Docker before marking work complete.

## Current Repository Map
> Note: This map will be updated when [specs/001-project-organization-and-skill.md](specs/001-project-organization-and-skill.md) is implemented.

- `config/` — declarative runtime config (`models.yaml`, `profile.yaml`)
- `specs/` — feature specifications (`TEMPLATE.md`, `001-project-organization-and-skill.md`)
- `src/config/` — typed settings & multi-model LLM factory
- `src/integrations/` — `Protocol` interfaces and mock adapters
- `src/graphs/` — LangGraph supervisor and subgraphs
- `src/api/` — FastAPI server and single-file dashboard UI (`static/index.html`)
- `src/state.py`, `src/runner.py`, `src/scheduler.py` — shared state, async SQLite runner, APScheduler
- `tests/` — deterministic unit and API tests
- `.devcontainer/` — VS Code Dev Container attached to Docker Compose

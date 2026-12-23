# Spec 001: Project Organization & Evolving Architecture Skill

- **Status:** `draft`
- **Date:** 2026-12-23
- **Skill Impact:** `create skills/agent-project-standard/SKILL.md` (initial baseline capturing this repository's standard layout, Docker-only workflow, spec workflow, and LangGraph conventions)

## 1. Context & Problem
Right now the repository works well, but a few top-level `src/` modules (`state.py`, `runner.py`, `scheduler.py`) sit loosely next to packages (`config/`, `graphs/`, `integrations/`, `api/`), docs are split between the root (`LEARNING_GUIDE.md`) and `src/integrations/README.md`, and `tests/` is flat.

Additionally, we want new future projects to start from the **same clean, Docker-only, spec-driven architecture**—and we want that reusable standard to **evolve automatically** alongside this repository as we learn and refine patterns.

## 2. Goals
1. Reorganize folders cleanly by responsibility with minimal nesting (easy to navigate while learning).
2. Centralize human-readable documentation under `docs/` and add a concise root `README.md`.
3. Create a version-controlled, reusable skill at `skills/agent-project-standard/SKILL.md` documenting the standard architecture, folder layout, Docker-only setup, Pyrefly/Dev Container setup, spec workflow, and LangGraph patterns.
4. Keep `AGENTS.md` enforcing that the skill is updated whenever architecture/layout conventions change.
5. Keep all existing functionality, Docker Compose setup, FastAPI routes, and all 19 tests passing without behavior changes.

## 3. Non-Goals
- Adding new agent capabilities (Gmail API, Jira Cloud API, new subgraphs).
- Changing `docker-compose.yml` service names, port mappings, or volume names.
- Introducing heavy Python packaging/build complexity (keep `[tool.uv] package = false`).

## 4. Proposed Folder Structure

```text
PersonalAgent/
├── AGENTS.md                         # Rules for coding agents (Docker, specs, living skill)
├── README.md                         # Quick-start, links to docs/ & specs/
├── Dockerfile
├── docker-compose.yml
├── pyproject.toml                    # Deps, pytest, ruff, pyrefly config
├── uv.lock
├── .env.example
├── .dockerignore
├── .gitignore
├── .devcontainer/
│   └── devcontainer.json             # Optional Docker-backed VS Code Dev Container
├── config/
│   ├── models.yaml                   # Per-role LLM routing (OpenRouter default)
│   └── profile.yaml                  # User profile & Jira target hours
├── docs/
│   ├── LEARNING_GUIDE.md             # Moved from repo root
│   └── integrations.md               # Moved from src/integrations/README.md
├── specs/
│   ├── TEMPLATE.md                   # Reusable feature spec template
│   └── 001-project-organization-and-skill.md
├── skills/
│   └── agent-project-standard/
│       └── SKILL.md                  # Reusable project-standard skill (evolves with repo)
├── src/
│   ├── __init__.py
│   ├── config/                       # Settings & multi-model LLM factory
│   │   ├── __init__.py
│   │   ├── models.py
│   │   └── settings.py
│   ├── agent/                        # Core LangGraph agent runtime & graphs
│   │   ├── __init__.py
│   │   ├── state.py                  # Moved from src/state.py
│   │   ├── runner.py                 # Moved from src/runner.py
│   │   └── graphs/                   # Moved from src/graphs/
│   │       ├── __init__.py
│   │       ├── supervisor.py
│   │       ├── email_jobs_graph.py
│   │       └── jira_graph.py
│   ├── integrations/                 # External API Protocols & mock/real adapters
│   │   ├── __init__.py
│   │   ├── base.py
│   │   └── mock.py
│   ├── scheduler/                    # Background cron orchestration
│   │   ├── __init__.py
│   │   └── jobs.py                   # Moved from src/scheduler.py
│   └── api/                          # FastAPI HTTP layer & lightweight UI
│       ├── __init__.py
│       ├── app.py
│       └── static/
│           └── index.html
└── tests/
    ├── __init__.py
    ├── unit/
    │   ├── __init__.py
    │   ├── test_models.py            # Moved from tests/test_models.py
    │   └── test_mock_integrations.py # Moved from tests/test_mock_integrations.py
    ├── agent/
    │   ├── __init__.py
    │   └── test_graphs.py            # Moved from tests/test_graphs.py
    └── api/
        ├── __init__.py
        └── test_api.py               # Moved from tests/test_api.py
```

## 5. Implementation Notes
- Update imports in `src/` and `tests/` for the moved modules:
  - `src.state` → `src.agent.state`
  - `src.runner` → `src.agent.runner`
  - `src.graphs.*` → `src.agent.graphs.*`
  - `src.scheduler` → `src.scheduler.jobs` (re-export `AgentScheduler` in `src/scheduler/__init__.py`)
- Update internal doc links in `AGENTS.md`, `docs/LEARNING_GUIDE.md`, and `docs/integrations.md`.
- Keep `Dockerfile` and `docker-compose.yml` entrypoint unchanged (`uvicorn src.api.app:app`).
- Create `skills/agent-project-standard/SKILL.md` with clear YAML frontmatter (`name`, `description`), bootstrap instructions for new projects, the standard tree above, and a concise **Changelog / Evolution** section starting at `v1.0.0`.
- Also make the skill easy to use globally if desired (document optional symlink to `~/.agents/skills/agent-project-standard`).

## 6. Acceptance Criteria
- [ ] All files moved to the structure in Section 4 with zero orphaned old files.
- [ ] `README.md` exists at the repo root with Docker Compose quick start and links to `AGENTS.md`, `docs/`, and `specs/`.
- [ ] `skills/agent-project-standard/SKILL.md` exists with valid frontmatter, architecture blueprint, Docker-only setup, Pyrefly/Dev Container pattern, spec workflow, and `v1.0.0` changelog entry.
- [ ] `AGENTS.md` repository map matches the new layout.
- [ ] `docker compose run --rm app ruff check src tests` passes with zero errors.
- [ ] `docker compose run --rm app pytest -v` passes all 19 tests with zero warnings.
- [ ] Live smoke check (`GET /api/models` and `GET /api/mock-state`) returns HTTP 200.
- [ ] Host workspace stays free of `.venv`, `.pytest_cache`, `.ruff_cache`, `data/`, and `__pycache__`.

## 7. Verification Plan
```bash
docker compose build
docker compose run --rm app ruff check src tests
docker compose run --rm app pytest -v
docker compose up -d
curl -sf http://127.0.0.1:8000/api/models
curl -sf http://127.0.0.1:8000/api/mock-state
docker compose down
```

## 8. Skill Evolution Checklist
- [x] Defines `skills/agent-project-standard/SKILL.md` as the baseline living standard (`v1.0.0`)
- [ ] Update `AGENTS.md` repository map once reorganization lands

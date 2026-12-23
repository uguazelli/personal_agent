# Spec 001: Project Organization, Function Structure & Evolving Standard Skill

- **Status:** `implemented`
- **Date:** 2026-12-23
- **Skill Impact:** `create skills/LangGraph-init/SKILL.md` (`v1.0.0` baseline capturing Python 3.11, `uv`, Docker Compose zero-local-installs, Pyrefly/Dev Container config, folder/function layout, anti-overengineering rules, and spec workflow)

---

## 1. Context & Problem
After reviewing our current codebase (`3,375` lines across `src/` and `tests/`) against modern Python, FastAPI, and official LangGraph best practices, four concrete readability issues stand out:

1. **Giant nested closures in subgraphs**:
   - `email_jobs_graph.py` (`444` lines) and `jira_graph.py` (`360` lines) put all 5 node functions *inside* a single 250–340 line `build_*_graph()` function. You have to scroll hundreds of lines to see the graph's nodes and edges, and you cannot import or unit-test individual nodes directly.
2. **Mixed responsibilities in `state.py` (`230` lines)**:
   - `state.py` currently holds LangGraph state schemas, YAML profile loading (`load_profile`, `get_daily_jira_target_hours`), and LLM structured-output invocation (`invoke_structured`).
   - `_dump_item()` is duplicated in both subgraph files.
3. **Generic `src` package name & scattered docs**:
   - Importing `from src.config...` uses `src` as a Python package name instead of a named package (official LangGraph & FastAPI layouts use a named package like `personal_agent/`).
   - Docs are split between root `LEARNING_GUIDE.md` and `src/integrations/README.md`, and there is no root `README.md`.
4. **No reusable project-standard skill yet**:
   - We want future projects to start from this exact clean, Docker-only, spec-driven standard—and evolve the skill automatically as this repo improves.

---

## 2. Design Principles (Anti-Overengineering Rules)
Because **you are the one reading and learning from this code**, every organizational choice must earn its keep:

1. **Flat is better than nested**: Never create a folder for a single file (e.g., keep `scheduler.py` as one file and keep `tests/` flat until it grows past ~10 files).
2. **No Java-style boilerplate layers**: No `services/`, `repositories/`, `controllers/`, or `crud/` folders that just pass calls through.
3. **Separate LangGraph wiring from node logic (when a graph is non-trivial)**:
   - Small graphs (`supervisor.py`, ~170 lines) stay in **one file**.
   - Larger subgraphs (`email_jobs`, `jira`) split into just **two files**:
     - `nodes.py`: Pydantic output models + **top-level** node functions (no giant nested closures).
     - `graph.py`: ~30–50 lines of `StateGraph` wiring (`add_node`, `add_edge`, `add_conditional_edges`, `compile`) so the entire workflow fits on **one screen**.
4. **Top-level functions with explicit dependencies**: Instead of nesting 5 closures inside `build_*_graph()`, define normal top-level node functions and bind dependencies cleanly with `functools.partial` (or a small typed `Deps` dataclass).
5. **Single clear home for every concern**:
   - Config, profile loading, and LLM helpers live in `config/`.
   - Pure state schemas and reducers live in `state.py`.
   - External API `Protocol`s and mock/real adapters live in `integrations/`.

---

## 3. Goals
1. Rename the Python package from bare `src/` to a named package `personal_agent/` (matching official LangGraph `my_agent/` and FastAPI `app/` conventions while staying 1 folder shallower than `src/personal_agent/`).
2. Refactor `email_jobs` and `jira` subgraphs into clean 2-file packages (`nodes.py` + `graph.py`) with top-level node functions and one-screen `graph.py` wiring; remove duplicate `_dump_item()`.
3. Slim `state.py` down to pure LangGraph state schemas + trace reducer by moving profile loading to `config/profile.py` (or `config/settings.py`) and `invoke_structured` to `config/models.py`.
4. Keep `scheduler.py`, `runner.py`, `api/app.py`, `supervisor.py`, and `tests/` **flat and simple** (no unnecessary subfolders).
5. Centralize docs under `docs/` (`LEARNING_GUIDE.md`, `integrations.md`) and add a concise root `README.md`.
6. Create the living standard skill at `skills/LangGraph-init/SKILL.md` (`v1.0.0`) documenting these exact layout, function, Docker, and spec rules.
7. Update `AGENTS.md`, `Dockerfile`, `docker-compose.yml`, and `pyproject.toml` to match, with all 19 tests and `ruff` passing inside Docker.

---

## 4. Non-Goals
- Adding new agent features (real Gmail/Jira APIs, new subgraphs, or new UI screens).
- Splitting `api/app.py` (235 lines) into multiple routers — it is already readable as a single file.
- Splitting `tests/` into nested `unit/` / `integration/` / `api/` folders (4 files are easier to scan flat).
- Adding `langgraph.json` right now (easy to add later if/when you want LangGraph Studio; the `personal_agent/` layout is already 100% compatible with it).

---

## 5. Proposed Folder & Function Structure

```text
PersonalAgent/
├── AGENTS.md                         # Coding-agent rules (Docker-only, specs, living skill)
├── README.md                         # Quick-start + links to docs/ and specs/
├── Dockerfile
├── docker-compose.yml
├── pyproject.toml                    # Dependencies, pytest, ruff, pyrefly
├── uv.lock
├── .env.example
├── .dockerignore
├── .gitignore
├── .devcontainer/
│   └── devcontainer.json             # Optional VS Code Dev Container
├── config/                           # Declarative YAML config (no Python code)
│   ├── models.yaml                   # Per-role OpenRouter model routing
│   └── profile.yaml                  # User profile & Jira target hours
├── docs/                             # Human documentation
│   ├── LEARNING_GUIDE.md             # Moved from repo root
│   └── integrations.md               # Moved from src/integrations/README.md
├── specs/                            # Spec-driven development history
│   ├── TEMPLATE.md
│   └── 001-project-organization-and-skill.md
├── skills/                           # Reusable agent skills (evolve with repo)
│   └── LangGraph-init/
│       └── SKILL.md
├── personal_agent/                   # Main Python package (flat, readable imports)
│   ├── __init__.py
│   ├── state.py                      # Pure LangGraph TypedDict states + trace reducer (~90 lines)
│   ├── runner.py                     # Async SQLite checkpointer + AgentRunner
│   ├── scheduler.py                  # APScheduler weekday cron jobs (1 file — no extra folder)
│   ├── config/
│   │   ├── __init__.py
│   │   ├── settings.py               # Typed .env settings + profile YAML loader
│   │   └── models.py                 # Role-based LLM factory + invoke_structured helper
│   ├── integrations/
│   │   ├── __init__.py
│   │   ├── base.py                   # Domain Pydantic models + @runtime_checkable Protocols
│   │   └── mock.py                   # Stateful JSON MockStore + mock clients
│   ├── graphs/
│   │   ├── __init__.py               # Exports build_supervisor_graph, build_email_jobs_graph, build_jira_graph
│   │   ├── supervisor.py             # Small router graph (stays 1 file)
│   │   ├── email_jobs/               # 2-file subgraph (444 lines split cleanly)
│   │   │   ├── __init__.py
│   │   │   ├── nodes.py              # Schemas + top-level node functions
│   │   │   └── graph.py              # ~40-line StateGraph wiring (fits on one screen)
│   │   └── jira/                     # 2-file subgraph (360 lines split cleanly)
│   │       ├── __init__.py
│   │       ├── nodes.py              # Schemas + validation guardrail + top-level node functions
│   │       └── graph.py              # ~40-line StateGraph wiring (fits on one screen)
│   └── api/
│       ├── __init__.py
│       ├── app.py                    # FastAPI app + routes (1 file — no empty router layers)
│       └── static/
│           └── index.html            # Single-file approval & trace dashboard
└── tests/                            # Flat test folder (easy to scan)
    ├── __init__.py
    ├── test_models.py
    ├── test_mock_integrations.py
    ├── test_graphs.py
    └── test_api.py
```

### How Functions Will Be Organized Inside Subgraphs
Before (hard to read — 340 lines indented inside one function):
```python
def build_email_jobs_graph(email_client, jobs_client, llm_factory):
    async def fetch_items(state): ...       # 40 lines nested
    async def triage_and_score(state): ...  # 90 lines nested
    async def draft_actions(state): ...     # 80 lines nested
    async def human_review(state): ...      # 30 lines nested
    async def execute_actions(state): ...   # 70 lines nested
    graph = StateGraph(EmailJobsState)
    ...
```

After (scannable in seconds):
- `personal_agent/graphs/email_jobs/nodes.py`: clean top-level functions (`fetch_items`, `triage_and_score`, `draft_actions`, `human_review`, `execute_actions`) with explicit parameters (e.g., `state` + `deps: EmailJobsDeps`), plus their Pydantic output schemas.
- `personal_agent/graphs/email_jobs/graph.py`: ~35 lines binding `functools.partial(node_fn, deps=deps)` into `StateGraph`, adding edges and conditional routes, and compiling.

---

## 6. Infrastructure & Config Updates
- `Dockerfile`: `COPY personal_agent/ ./personal_agent/` and `CMD ["uvicorn", "personal_agent.api.app:app", ...]`
- `docker-compose.yml`: bind-mount `./personal_agent:/app/personal_agent` and update reload command to `personal_agent.api.app:app`.
- `AGENTS.md`: update commands (`ruff check personal_agent tests`) and the Repository Map.
- `pyproject.toml`: keep `pythonpath = ["."]`, `search-path = ["."]`; update any `src` references if present.
- `skills/LangGraph-init/SKILL.md`: create the living skill (`v1.0.0`) capturing this exact structure, anti-overengineering rules, Docker-only workflow, Pyrefly/Dev Container setup, and spec workflow.

---

## 7. Acceptance Criteria
- [x] Codebase reorganized to the exact tree in Section 5 with zero leftover `src/` files.
- [x] `email_jobs` and `jira` subgraphs use top-level node functions in `nodes.py` and one-screen wiring in `graph.py` (no giant nested closures, no duplicated `_dump_item()`).
- [x] `personal_agent/state.py` contains only state schemas and trace reducer helpers.
- [x] `README.md` exists at repo root; docs live under `docs/`.
- [x] `skills/LangGraph-init/SKILL.md` exists with valid YAML frontmatter, bootstrap guide, anti-overengineering rules, and `v1.0.0` changelog.
- [x] `AGENTS.md` updated to match the new package name and layout.
- [x] `docker compose build` succeeds cleanly.
- [x] `docker compose run --rm app ruff check personal_agent tests` passes with zero errors.
- [x] `docker compose run --rm app pytest -v` passes all tests with zero warnings.
- [x] Live smoke check (`GET /api/models`) returns HTTP 200.
- [x] Host workspace stays free of `.venv`, `.pytest_cache`, `.ruff_cache`, `data/`, and `__pycache__`.

## 8. Verification Results
- `docker compose build` → `Image personalagent-app Built 2.8s` (exit 0)
- `docker compose run --rm app ruff check personal_agent tests` → `All checks passed!` (exit 0)
- `docker compose run --rm app pytest -v` → `19 passed in 2.52s` (zero warnings, exit 0)
- Live Docker HTTP check → `GET http://127.0.0.1:8000/api/models` returned `HTTP 200` with all 5 roles, scheduler status, and boolean `api_keys_configured` (`openrouter: true`, no secrets leaked). Container stopped and removed cleanly with `docker compose down`.

## 9. Skill Evolution Checklist
- [x] Created `skills/LangGraph-init/SKILL.md` (`v1.0.0`) as the living standard
- [x] Updated `AGENTS.md` repository map and lint command

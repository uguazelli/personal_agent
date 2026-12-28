---
name: LangGraph-init
description: >-
  Bootstrap or evolve a Python 3.11 + LangGraph + FastAPI + Docker Compose agent
  project using this standard architecture: zero local installs (uv inside
  Docker), spec-driven development, AGENTS.md, role-based OpenRouter routing,
  HITL interrupt() approvals, Protocol-based adapters with unconfigured defaults, and readable
  anti-overengineering folder/function organization.
---

# LangGraph-init — Standard Agent Project Architecture

Use this skill when starting a new LangGraph agent project or checking whether
an existing project follows the evolving standard.

> **Living Skill Rule:** Whenever a project change modifies the folder layout,
> Python/uv/Docker setup, Pyrefly/Dev Container config, LangGraph patterns, or
> spec workflow, update this `SKILL.md` and bump the Changelog section in the
> same commit.

---

## 1. Tech Stack Baseline
- **Python:** `3.11` (`python:3.11-slim` base image, `requires-python = ">=3.11"`)
- **Package Manager:** `uv` (`ghcr.io/astral-sh/uv:latest` inside Docker; `uv.lock` committed for frozen builds; `[tool.uv] package = false`)
- **Agent Framework:** `langgraph`, `langgraph-checkpoint-sqlite`, `aiosqlite`, `langchain-core`, `langchain-openai`
- **Multi-Model Routing:** **OpenRouter** by default (`ChatOpenAI(base_url="https://openrouter.ai/api/v1")`), configured declaratively per role in `config/models.yaml`, with optional extras (`gemini`, `anthropic`, `ollama`) loaded lazily
- **Web, UI & Scheduler:** `fastapi`, `uvicorn[standard]`, `apscheduler<4`, plus `langgraph-cli[inmem]` (`studio` service on port `2024`) for **LangGraph Studio** and **Agent Chat UI** (no custom static frontend to maintain)
- **Config & Validation:** `pydantic`, `pydantic-settings`, `pyyaml`, `python-dotenv`
- **Quality & Testing (dev group):** `langgraph-cli[inmem]`, `pytest`, `pytest-asyncio`, `httpx`, `ruff`

---

## 2. Standard Repository Layout (Flat & Readable)

```text
<ProjectName>/
├── AGENTS.md                         # Rules for coding agents (Docker, specs, living skill)
├── README.md                         # Quick-start & links to docs/, specs/, skills/
├── Dockerfile                        # python:3.11-slim + uv frozen install
├── docker-compose.yml                # app (8000) + studio (2024), named data volume, /tmp caches
├── langgraph.json                    # LangGraph CLI manifest for Studio / Agent Chat UI
├── pyproject.toml                    # Dependencies, pytest, ruff, pyrefly config
├── uv.lock
├── .env.example                      # Documented env vars (never commit .env)
├── .dockerignore
├── .gitignore
├── .devcontainer/
│   └── devcontainer.json             # Optional Docker-backed VS Code Dev Container
├── config/                           # Declarative YAML config (no Python code)
│   ├── models.yaml                   # Per-role LLM routing
│   └── profile.yaml                  # User/domain preferences
├── docs/                             # Human documentation
│   ├── LEARNING_GUIDE.md
│   └── integrations.md
├── specs/                            # Spec-driven feature history
│   ├── TEMPLATE.md
│   └── 001-<slug>.md
├── skills/
│   └── LangGraph-init/
│       └── SKILL.md                  # This living standard
├── <package_name>/                   # Named Python package (NOT bare src/)
│   ├── __init__.py
│   ├── state.py                      # Pure TypedDict states + Annotated reducers + helpers
│   ├── agents_registry.py            # Single source of truth for agent prompts, roles & tools
│   ├── studio.py                     # langgraph dev entrypoint (graphs compiled with checkpointer=None)
│   ├── runner.py                     # Async SQLite checkpointer + execution wrapper
│   ├── scheduler.py                  # APScheduler cron triggers (1 file, editable 5-field cron)
│   ├── telegram_bot.py               # Optional Telegram polling entry point (1 file)
│   ├── config/
│   │   ├── __init__.py
│   │   ├── settings.py               # BaseSettings (.env) + YAML profile loader
│   │   ├── runtime.py                # Write-only data/runtime_config.json overrides
│   │   └── models.py                 # Role-based get_llm(role) + invoke_structured()
│   ├── integrations/
│   │   ├── __init__.py
│   │   ├── base.py                   # Domain Pydantic models + @runtime_checkable Protocols
│   │   └── unconfigured.py           # Default unconfigured Protocol adapters (real clients plug in here)
│   ├── tools/
│   │   ├── __init__.py
│   │   └── <domain>.py               # Reusable @tool factories (1 file per domain, e.g., email.py, jira.py)
│   ├── graphs/
│   │   ├── __init__.py
│   │   ├── supervisor.py             # Small router graph + optional read-only ToolNode loop
│   │   └── <workflow>/               # Non-trivial subgraph (2 files)
│   │       ├── __init__.py
│   │       ├── nodes.py              # Deps dataclass, output schemas, top-level nodes
│   │       └── graph.py              # ~35-50 lines of StateGraph wiring (one screen)
│   └── api/
│       ├── __init__.py
│       └── app.py                    # FastAPI JSON API factory create_app() + discovery GET /
└── tests/                            # Flat test folder (easy to scan)
    ├── __init__.py
    ├── test_models.py
    ├── fakes.py                      # In-memory fake clients strictly for pytest
    ├── test_integrations.py
    ├── test_graphs.py
    └── test_api.py
```

---

## 3. Anti-Overengineering Rules
1. **Flat is better than nested:** never create a folder for a single file (keep `scheduler.py` and `api/app.py` as single files; keep `tests/` flat until it exceeds ~10 files).
2. **No Java-style boilerplate layers:** avoid empty `services/`, `repositories/`, `controllers/`, or `crud/` folders.
3. **Separate graph wiring from node logic only when a graph gets large:**
   - Small router graphs (`supervisor.py`) stay in 1 file.
   - Multi-step subgraphs split into just 2 files:
     - `nodes.py`: frozen `Deps` dataclass + Pydantic output schemas + **top-level** node functions taking `(state, *, deps)`.
     - `graph.py`: ~35–50 lines binding `functools.partial(node_fn, deps=deps)` into `StateGraph`, adding edges, and compiling.
4. **One clear home per concern:** settings/profile YAML in `config/settings.py`, LLM factory & `invoke_structured` in `config/models.py`, pure `TypedDict` state & reducers in `state.py`.
5. **Classes, schemas, and states first; helpers below:** in every module, define main classes, Pydantic schemas, `Protocol`s, and `TypedDict` states at the top (immediately after imports/constants) and place private helpers, seed data, and utility functions below them. Use `from __future__ import annotations` so forward references (like `Annotated[..., append_trace]`) resolve cleanly.
6. **Agent loop vs deterministic node:** use an LLM tool-calling loop (`bind_tools` + `ToolNode` + `tools_condition`) only when steps are unpredictable (e.g., interactive Q&A, browser navigation). Use deterministic Python nodes when steps are predictable (e.g., posting human-approved Jira worklogs or appending approved spreadsheet rows).
7. **`integrations/` vs `tools/` boundary:** keep low-level API/MCP clients and `Protocol`s in `integrations/`. Put thin, reusable LangChain `@tool` factories (`build_<domain>_tools(client)`) in `tools/<domain>.py` (one file per tool domain, not one file per function) **only** for capabilities an LLM chooses to invoke dynamically.
8. **Single-workflow learning repos:** when focusing on one workflow (no multi-agent routing or dynamic tool calling), omit `supervisor.py`, `tools/`, and `agents_registry.py`, and compile the sole graph directly in `runner.py` and `studio.py`.

---

## 4. Docker-Only Workflow (Zero Local Installs)
Never create `.venv` or leave `.pytest_cache` / `.ruff_cache` / `__pycache__` on the host machine.

Key `Dockerfile` pattern:
- Base: `python:3.11-slim`
- Copy `uv` from `ghcr.io/astral-sh/uv:latest`
- Env: `PYTHONDONTWRITEBYTECODE=1`, `PYTHONUNBUFFERED=1`, `UV_LINK_MODE=copy`, `PATH="/app/.venv/bin:$PATH"`
- Layer-cache deps: `COPY pyproject.toml uv.lock ./` then `RUN uv sync --frozen --dev --no-install-project`
- Run `uvicorn <package_name>.api.app:app --host 0.0.0.0 --port 8000`

Key `docker-compose.yml` pattern:
- `env_file: [{ path: .env, required: false }]`
- Redirect caches inside container: `PYTEST_ADDOPTS="-o cache_dir=/tmp/pytest_cache"`, `RUFF_CACHE_DIR="/tmp/ruff_cache"`
- Bind-mount `./<package_name>`, `./config`, `./tests` for fast reload & test runs
- Persist SQLite checkpoints and runtime config in a named Docker volume (`agent_data:/app/data`)
- **Docker Compose Watch (`develop.watch`):**
  - `action: rebuild` on `pyproject.toml`, `uv.lock`, and `Dockerfile` (auto-rebuilds when dependencies or image change)
  - `action: sync+restart` on `./config` (restarts cleanly on YAML config changes)
  - `action: sync` on `./<package_name>` and `./tests` (ignoring `**/__pycache__`), paired with `uvicorn --reload`

Host IDE ergonomics (zero local installs):
- `pyproject.toml` `[tool.pyrefly]`: `search-path = ["."]` + `ignore-missing-imports` for third-party modules installed inside Docker.
- `pyproject.toml` `[tool.pytest.ini_options]`: `asyncio_mode = "auto"`, `asyncio_default_fixture_loop_scope = "function"`, `pythonpath = ["."]`.
- `.vscode/settings.json` (gitignored): fallback Pylance overrides for host editing.
- `.devcontainer/devcontainer.json`: attaches VS Code directly to `docker-compose.yml` (`python.defaultInterpreterPath: "/app/.venv/bin/python"`) with Python, Pyrefly, and Ruff extensions.

Standard commands:
```bash
docker compose build
docker compose up --build --watch
docker compose run --rm app ruff check <package_name> tests
docker compose run --rm app pytest -v
```

---

## 5. LangGraph & Safety Conventions
- **State & Reducers:** use `TypedDict(total=False)` with `Annotated[list[AnyMessage], add_messages]` and a deduplicating append-only `trace` reducer so subgraphs never double-log shared entries.
- **Role-Based LLM Routing:** always resolve models via `get_llm(role)` + `config/models.yaml`; never hardcode model names inside nodes.
- **Structured Outputs + Stubs:** use `invoke_structured(llm, Schema, messages)` so production models use `.with_structured_output()` and unit-test stubs fall back cleanly to JSON.
- **Protocol-Based Adapters:** place external clients behind `@runtime_checkable` `Protocol` interfaces in `integrations/base.py`. Provide safe `Unconfigured*Client` defaults (reads return `[]`, writes raise `IntegrationNotConfiguredError`) in `integrations/unconfigured.py` and inject real adapters directly into `AgentRunner`.
- **HITL by Default:** every external write action must pause at LangGraph `interrupt(payload)` with a deterministic validation guardrail before review and execute only approved items after `Command(resume=decision)`.
- **Deterministic Tests:** inject stub LLMs, `tmp_path` SQLite, and in-memory fakes from `tests/fakes.py` so `pytest` never makes network calls or requires API keys.
- **Secrets:** never commit `.env` or return API keys/tokens in API responses, UI fields, or logs (only booleans like `api_keys_configured` / `telegram_bot_token_configured`). UI-managed runtime overrides (Telegram, LLM provider API keys, and per-role `model_overrides`) belong in gitignored `data/runtime_config.json` inside the persistent Docker volume (`write-only` secrets: blank input preserves existing, explicit `clear_<secret>` clears) — `.env` is optional when defaults suffice.
- **Channel Allowlists:** messaging entry points (e.g., Telegram) must fail closed — an empty or unlisted user-ID allowlist denies all commands and approval callbacks.
- **Off-the-Shelf Agent UI (`langgraph dev`):** export compiled graphs (with `checkpointer=None`) from `studio.py` via `langgraph.json`, run `langgraph dev --host 0.0.0.0 --port 2024 --no-browser` as a `studio` Compose service, and connect either **LangGraph Studio** (`https://smith.langchain.com/studio/?baseUrl=http://127.0.0.1:2024`) or **Agent Chat UI** (`https://agentchat.vercel.app/`) instead of maintaining a custom frontend.

---

## 6. Spec-Driven Development Workflow
1. Create a feature branch (e.g., `feat/NNN-<short-slug>`).
2. Draft `specs/NNN-<short-slug>.md` from `specs/TEMPLATE.md` (`Status: draft`).
3. Align with the user on goals, non-goals, layout/API changes, and skill impact.
4. Implement strictly within the approved spec scope.
5. Verify in Docker (`docker compose build`, `ruff check`, `pytest -v`, smoke check).
6. Update the spec to `Status: implemented` with verification results and update this skill + `AGENTS.md` if conventions changed.

---

## 7. Changelog / Evolution
- **v1.12.0 (2026-12-27) — Spec 012:** Study-first cleanup for single-workflow repos: deleted `runner.py` (`AgentRunner`) so FastAPI, APScheduler, and Telegram invoke `await graph.ainvoke({})` directly (with default `email_client` wired inside `build_email_job_watch_graph()`), moved SQLite `notified_emails` deduplication directly into graph nodes via stdlib `sqlite3` (works identically in LangGraph Studio, dropping `aiosqlite`), OpenRouter-only `config/models.py`, direct `llm.with_structured_output()` (dropping `invoke_structured()`), `Annotated[list[dict[str, Any]], operator.add]` reducer in `state.py`, `UnconfiguredEmailClient` folded into `integrations/base.py`, flat single-job `scheduler.py` constants and direct `api/app.py` trigger route (no `{task}`/`/api/webhooks`), shared `FakeStructuredLLM` in `tests/fakes.py`, and removal of unused `langgraph-checkpoint-sqlite` / `python-dotenv` / direct provider extras.
- **v1.11.0 (2026-12-27) — Spec 011:** Simplified single-workflow runner further by dropping `data/runtime_config.json` (`config/runtime.py`), `runs_meta` / `GET /api/runs`, and `AsyncSqliteSaver` from non-HITL workflows: configure purely via `.env` + YAML, open SQLite only for workflow deduplication (`notified_emails`), and expose a single `run_watch()` method calling `ainvoke()`.
- **v1.10.0 (2026-12-27) — Spec 010:** Documented the single-workflow direct-runner pattern for focused learning repos: omit `supervisor.py`, `tools/`, and `agents_registry.py`, narrow `integrations/` to the active read-only `Protocol`, and compile the sole graph (`email_job_watch`) directly in `runner.py` and `studio.py` alongside Telegram alerts.
- **v1.9.0 (2026-12-27) — Spec 009:** Added read-only `integrations/imap_email.py` (`ImapEmailClient` using stdlib `imaplib` + `email`) and `graphs/email_job_watch/` subgraph (2-file pattern, SQLite `notified_emails` deduplication, cost-aware LLM skip when empty, silent-when-empty 3x/day cron, rich HTML Telegram alert formatting).
- **v1.8.0 (2026-12-26) — Spec 008:** Removed custom `api/static/` dashboard UI and replaced with `langgraph.json` + `studio.py` + `studio` Compose service (`langgraph dev` on port `2024`) so **LangGraph Studio** and **Agent Chat UI** can connect directly; `GET /` now returns a JSON discovery payload.
- **v1.7.0 (2026-12-25) — Spec 007:** Added `agents_registry.py` as the single source of truth for agent prompts, model roles, and bound tools (exposing editable `prompt_overrides` and fixing `safe_model_label()` to respect `model_overrides`). Split dashboard config into **Agents** (prompts/tools/models) and **Triggers** (editable 5-field cron schedules + optional write-only secret `POST /api/webhooks/{task}`), removing accidental sidebar/empty-state quick triggers.
- **v1.6.0 (2026-12-25) — Spec 006:** Removed runtime `MockStore`, `mock_state.json`, `/api/mock-state` endpoints, and mock UI panels. Replaced with `integrations/unconfigured.py` defaults (quiet `[]` reads, explicit `IntegrationNotConfiguredError` writes), direct client injection on `AgentRunner`, and test-only doubles in `tests/fakes.py`.
- **v1.5.1 (2026-12-24) — Spec 005:** Extended `data/runtime_config.json` convention to include write-only LLM provider API keys, `ollama_base_url`, and per-role `model_overrides` (making `.env` optional), plus `static/favicon.svg`.
- **v1.5.0 (2026-12-24) — Spec 004:** Split zero-build dashboard into modular `api/static/` (`index.html`, `styles.css`, `app.js`) served at `/static` and standardized modern theming (`<meta name="color-scheme" content="light dark">`, inline FOUC-prevention script, `light-dark()` tokens, `@media (prefers-color-scheme: dark)` fallback, `@media (forced-colors: active)` safe borders, quick toggle + 3-state System/Light/Dark in Settings).
- **v1.4.0 (2026-12-24) — Spec 003:** Added single-file Telegram long-polling entry point (`telegram_bot.py` sharing `AgentRunner`, fail-closed allowlist, HITL inline buttons), persistent write-only `data/runtime_config.json` (`config/runtime.py`), and `GET`/`PUT /api/settings` with dashboard Settings tab.
- **v1.3.0 (2026-12-23) — Spec 002:** Added reusable `tools/` layer (`build_<domain>_tools(client)` factory pattern, one file per domain), documented the `integrations/` vs `tools/` boundary, added agent-loop vs deterministic-node guidance, and wired read-only tools into `direct_chat` via LangGraph `ToolNode` + `tools_condition`.
- **v1.2.0 (2026-12-23):** Added Docker Compose Watch (`develop.watch`) pattern: auto-rebuild on `pyproject.toml`/`uv.lock`/`Dockerfile`, `sync+restart` on `config/`, and `sync` on code/tests (`docker compose up --build --watch`).
- **v1.1.0 (2026-12-23):** Added top-down file readability rule: classes, Pydantic schemas, `Protocol`s, and `TypedDict` states go at the top of each module; helper functions and seed data go below (enabled by `from __future__ import annotations`).
- **v1.0.0 (2026-12-23) — Spec 001:** Initial baseline established in `PersonalAgent`: Python 3.11, `uv`, Docker Compose zero-local-install setup, Pyrefly + Dev Container config, named package layout (`personal_agent/`), 2-file subgraph pattern (`nodes.py` + `graph.py`), pure `state.py`, role-based OpenRouter routing, mock-first `Protocol`s, HITL `interrupt()`, `AGENTS.md`, and spec-driven workflow.

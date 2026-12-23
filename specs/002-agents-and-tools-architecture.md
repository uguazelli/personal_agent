# Spec 002: Agent-per-Folder & Reusable Tools Architecture

- **Status:** `implemented`
- **Date:** 2026-12-23
- **Skill Impact:** `update skills/LangGraph-init/SKILL.md` (`v1.3.0` — document `tools/` vs `integrations/` boundary, one-file-per-tool-domain rule, and when to use an LLM tool-calling agent vs deterministic node)

---

## 1. Context & Problem
As we prepare to add real capabilities — **Playwright job applications**, **conversational weekly updates**, **Jira REST API**, and **Google Sheets MCP** — we want a clean, predictable place for reusable LangChain/LangGraph `@tool` definitions without duplicating `integrations/` or over-engineering simple deterministic calls.

We also want our agent architecture to reflect two core principles:
1. **Use an LLM agent loop only when steps are unpredictable** (e.g., navigating arbitrary job forms with Playwright or interviewing the user for weekly updates); **use deterministic Python nodes** when steps are predictable (e.g., logging approved hours to Jira or appending approved rows to Sheets).
2. **One folder per multi-step agent** (single file if small) and **one file per tool domain** under `personal_agent/tools/` so tools can be reused across agents.

---

## 2. Goals
1. Introduce `personal_agent/tools/` for reusable LangChain `@tool` wrappers (one file per tool/service domain, **not** one file per single function).
2. Establish a crystal-clear boundary between:
   - `personal_agent/integrations/` — low-level API, MCP, browser, or mock clients (auth, HTTP, `Protocol`s, domain Pydantic models).
   - `personal_agent/tools/` — thin `@tool` factories/wrappers delegating to `integrations/` clients, used **only** when an LLM agent decides which tool to call (`.bind_tools(...)`).
3. Provide the first reusable tool modules (`personal_agent/tools/email.py`, `personal_agent/tools/jira.py`) backed by our existing `Protocol` interfaces (working with both mock and future real adapters) plus deterministic unit tests.
4. Wire those read-only tools into `direct_chat` using LangGraph's native tool-calling loop (`bind_tools` + `ToolNode` + `tools_condition`) so you can ask *"What Jira tickets are assigned to me?"* or *"Summarize my unread emails"* directly in chat.
5. Document the pattern, anti-overengineering boundary, and target multi-agent roadmap (`email_jobs`, `job_applier`, `weekly_updates`) in `AGENTS.md` and `skills/LangGraph-init/SKILL.md` (`v1.3.0`).

---

## 3. Non-Goals
- Building the full Playwright browser automation flow yet (belongs in its own focused Spec 003).
- Connecting real Gmail, Jira Cloud, or Google Sheets MCP credentials yet (each real integration will have its own focused spec).
- Wrapping deterministic post-approval write calls in unnecessary `@tool`s — deterministic nodes continue calling `integrations/` clients directly.

---

## 4. Proposed Design

### Target Folder Layout
```text
personal_agent/
├── config/                    # Settings, profile loader, OpenRouter role factory
├── integrations/              # Low-level clients & Protocols (auth, HTTP, mock/real)
│   ├── __init__.py
│   ├── base.py
│   └── mock.py
├── tools/                     # [NEW] Reusable LangChain @tool factories (1 file per domain)
│   ├── __init__.py            # Re-exports build_*_tools helpers
│   ├── email.py               # Read/search/draft email tools (wraps EmailClient)
│   └── jira.py                # Query assigned issues / worklogs tools (wraps JiraClient)
├── graphs/                    # 1 folder per multi-step agent; 1 file for small routers
│   ├── __init__.py
│   ├── supervisor.py          # Single-file router
│   ├── email_jobs/            # nodes.py + graph.py
│   └── jira/                  # nodes.py + graph.py
├── api/                       # FastAPI app + single-file dashboard
├── state.py                   # Pure TypedDict states + trace reducer
├── runner.py                  # Async SQLite checkpointer + AgentRunner
└── scheduler.py               # APScheduler weekday cron jobs
```

*(Future specs will drop new tool files directly into `personal_agent/tools/` — e.g., `browser.py` for Playwright, `sheets_mcp.py` for Google Sheets MCP — and new agents into `personal_agent/graphs/` — e.g., `job_applier/` and `weekly_updates/`.)*

### Tool Factory Pattern (Clean Dependency Injection, Zero Globals)
Because tools need access to an injected client (mock in tests, real in production) without relying on mutable globals, each tool module exposes a small factory function returning a list of `@tool` objects:

```python
# personal_agent/tools/jira.py
from langchain_core.tools import BaseTool, tool
from personal_agent.integrations.base import JiraClient


def build_jira_tools(jira_client: JiraClient) -> list[BaseTool]:
    """Build reusable read-only Jira tools backed by any JiraClient adapter."""

    @tool
    def list_assigned_jira_issues() -> list[dict]:
        """List Jira issues currently assigned to the user."""
        return [issue.model_dump() for issue in jira_client.get_my_issues()]

    @tool
    def list_jira_worklogs_for_date(target_date: str) -> list[dict]:
        """List Jira worklogs already logged on a given YYYY-MM-DD date."""
        return [w.model_dump() for w in jira_client.get_worklogs_for_date(target_date)]

    return [list_assigned_jira_issues, list_jira_worklogs_for_date]
```

**Why this pattern works well:**
- **Reusable across any agent**: `supervisor`, `weekly_updates`, or a future chat agent can all bind `build_jira_tools(jira_client)` with one line.
- **Safe by default**: Write tools that mutate external systems are never exposed directly to an unguarded LLM loop without a HITL `interrupt()` boundary.
- **100% testable**: Pass `MockJiraClient(tmp_store)` in pytest with zero network calls.
- **Top-down readable**: Each file stays short (~40–80 lines), one domain per file.

### Wiring Read-Only Tools into `direct_chat` (Teaches LangGraph Tool-Calling Loop)
In `supervisor.py`:
- Bind read-only tools (`build_email_tools(email_client)` + `build_jira_tools(jira_client)`) to the `chat` role LLM via `llm.bind_tools(chat_tools)` (with graceful fallback if a unit-test stub LLM does not implement `bind_tools`).
- Add a LangGraph `ToolNode(chat_tools)` (`direct_chat_tools`) and conditional edge `tools_condition` so `direct_chat` can loop `direct_chat -> direct_chat_tools -> direct_chat` until it has the data needed to answer, then finish at `END`.
- Only **read-only** tools are bound to `direct_chat` (no write tools — all external writes remain gated by `interrupt()` inside `email_jobs` and `jira`).

---

## 5. Decisions Confirmed
- **Folder name**: Kept `personal_agent/graphs/` (accurate for both structured workflows and ReAct tool-calling agents).
- **Read-only tool wiring**: Wired `build_email_tools` and `build_jira_tools` into `direct_chat` via LangGraph `ToolNode` + `tools_condition`.

---

## 6. Acceptance Criteria
- [x] `personal_agent/tools/` exists with `email.py` and `jira.py` (one file per tool domain) delegating to `EmailClient` and `JiraClient` `Protocol`s.
- [x] Tools are constructed via dependency-injected `build_*_tools(client)` factories (no global state).
- [x] `direct_chat` in `supervisor.py` binds read-only email & Jira tools via a LangGraph `ToolNode` + `tools_condition` loop and records tool usage in `trace`.
- [x] Unit tests in `tests/test_tools.py` and `tests/test_graphs.py` verify tool schemas, mock invocation, and the `direct_chat` tool-calling loop without network calls.
- [x] `AGENTS.md` and `skills/LangGraph-init/SKILL.md` (`v1.3.0`) document the `integrations/` vs `tools/` boundary, one-file-per-tool-domain rule, and agent-vs-deterministic-node guidance.
- [x] `docker compose run --rm app ruff check personal_agent tests` passes with zero errors.
- [x] `docker compose run --rm app pytest -v` passes all tests with zero warnings.
- [x] Host workspace stays free of `.venv`, `.pytest_cache`, `.ruff_cache`, `data/`, and `__pycache__`.

---

## 7. Verification Results
- `docker compose run --rm app ruff check personal_agent tests` → `All checks passed!` (exit 0)
- `docker compose run --rm app pytest -v` → `27 passed in 2.80s` (zero warnings, exit 0)
- Host workspace check → `HOST_CLEAN` (zero `.venv`, `.pytest_cache`, `.ruff_cache`, `data/`, or `__pycache__`)

---

## 8. Skill Evolution Checklist
- [x] Updated `skills/LangGraph-init/SKILL.md` to `v1.3.0` (`tools/` layout, `build_*_tools()` factory pattern, `integrations/` vs `tools/` boundary, agent vs deterministic node rule)
- [x] Updated `AGENTS.md` repository map and architecture rules

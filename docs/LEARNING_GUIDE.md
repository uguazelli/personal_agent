# PersonalAgent Learning Guide

This project is structured so you can learn **LangGraph** incrementally while
building a useful personal assistant: email & job triage, daily Jira worklog
planning, human-in-the-loop (HITL) approvals, multi-model routing via OpenRouter,
and scheduled background runs.

## Milestone Map

| Milestone | Files to Study | Core Concepts |
| --- | --- | --- |
| **1. Foundations & Multi-Model Config** | `config/models.yaml`, `config/profile.yaml`, `personal_agent/config/settings.py`, `personal_agent/config/models.py`, `personal_agent/integrations/base.py`, `personal_agent/integrations/unconfigured.py` | Typed settings, Protocol-based adapters, per-role LLM routing (`openrouter`), safe defaults |
| **2. State & Reducers** | `personal_agent/state.py` | `TypedDict` state schemas, `Annotated` reducers (`add_messages`, append-only `trace`) |
| **3. Subgraphs & Conditional Edges** | `personal_agent/graphs/email_jobs/`, `personal_agent/graphs/jira/` | Top-level node functions (`nodes.py`), one-screen wiring (`graph.py`), structured outputs, deterministic Python guardrails, conditional branching |
| **4. Human-in-the-Loop & Checkpointing** | `personal_agent/graphs/email_jobs/nodes.py`, `personal_agent/graphs/jira/nodes.py`, `personal_agent/runner.py` | `interrupt()`, `Command(resume=...)`, `AsyncSqliteSaver`, thread IDs, resuming across restarts |
| **5. Supervisor, API, Scheduler & UI** | `personal_agent/graphs/supervisor.py`, `personal_agent/scheduler.py`, `personal_agent/api/app.py`, `personal_agent/api/static/index.html` | Multi-agent routing, APScheduler cron triggers, FastAPI lifecycle, approval inbox dashboard |

---

## Milestone 1: Foundations & Multi-Model Routing

**Concept:** Keep side effects behind clean `Protocol` interfaces and route LLM
calls by *role* instead of hard-coding model names in nodes.

- Fast/cheap models handle routing, classification, and planning (`supervisor`,
  `triage`, `jira_planner`, `chat`).
- Stronger models handle nuanced writing (`writer`).
- Changing a model takes one line in `config/models.yaml`—zero Python edits.

**Hands-on exercises:**
1. Copy `.env.example` to `.env` and add your `OPENROUTER_API_KEY`.
2. Edit `config/profile.yaml` with your real target roles, skills, and
   `daily_target_hours`.
3. Inspect `personal_agent/config/models.py` and trace how `get_llm("writer")` returns a
   `ChatOpenAI` instance configured for `https://openrouter.ai/api/v1`.
4. Swap `writer` in `config/models.yaml` to another OpenRouter model and confirm
   the dashboard's **Model Routing** panel and run trace reflect the new label.

---

## Milestone 2: State & Reducers

**Concept:** Every LangGraph node receives the current state dict and returns a
*partial update*. Reducers control how updates merge into existing state:

- Plain fields overwrite the previous value (e.g., `intent`).
- `Annotated[list[AnyMessage], add_messages]` appends messages cleanly.
- An append-only trace reducer accumulates every node's `{node, model, summary,
  timestamp}` so you can inspect the exact execution path in the UI.

**Hands-on exercises:**
1. Read `personal_agent/state.py` and identify which fields overwrite vs. append.
2. Notice why storing plain JSON-serializable dicts in state matters when
   checkpointing to SQLite.

---

## Milestone 3: Subgraphs, Structured Outputs & Guardrails

**Concept:** Break workflows into small, single-purpose subgraphs where LLMs
handle judgment calls and plain Python handles validation. Each subgraph separates
top-level node functions (`nodes.py`) from one-screen wiring (`graph.py`).

- **Email & Jobs subgraph** (`personal_agent/graphs/email_jobs/`):
  `fetch_items -> triage_and_score -> (conditional) draft_actions -> human_review -> execute_actions`
- **Jira Hours subgraph** (`personal_agent/graphs/jira/`):
  `fetch_jira_context -> propose_worklogs -> validate_proposal -> human_review -> submit_worklogs`

Notice that `validate_proposal` is **100% deterministic Python**—never rely on
an LLM alone to enforce business rules like "no negative hours" or "issue key
must exist".

**Hands-on exercises:**
1. Run `docker compose run --rm app pytest -v tests/test_graphs.py` and read how stub LLMs test the
   entire graph with zero API calls or network cost.
2. Add a fake email in `tests/fakes.py` and run
   **"Check Emails & Jobs"** from the UI to see whether `triage_and_score`
   classifies it as `ignore`, `reply`, or `job_lead`.
3. Add a custom validation rule in `personal_agent/graphs/jira/nodes.py`
   (`validate_proposal`) — e.g., warning if any single ticket receives more than
   6 hours in a day.

---

## Milestone 4: Human-in-the-Loop (`interrupt()`) & Checkpointing

**Concept:** Calling `interrupt(payload)` pauses graph execution mid-node and
persists the full state to SQLite via `AsyncSqliteSaver`. Later—even after a
server restart—calling `Command(resume=decision)` resumes the graph at the exact
same point, passing `decision` back as the return value of `interrupt()`.

**Hands-on exercises:**
1. Trigger **Fill Jira Hours**, watch the run enter `waiting_approval`.
2. Restart the container (`docker compose restart`) while the run is paused.
   Reload the UI—the paused approval card should still be there!
3. Edit an hour value in the Approval Inbox, click **Approve & Log**, and verify
   the run trace and persisted state record your edited hours (not the original draft).
4. Trigger **Check Emails & Jobs** again, reject all items, and confirm no
   emails or applications were sent.

---

## Milestone 5: Supervisor, Scheduler & Dashboard

**Concept:** A top-level supervisor graph classifies free-form chat messages
into `email_jobs`, `jira_hours`, or `direct_chat`. Scheduled jobs reuse the
exact same graph via `trigger_scheduled(task)` with a `forced_intent` so morning
and end-of-day runs bypass intent classification.

**Hands-on exercises:**
1. Start the server: `docker compose up --build`.
2. Open `http://127.0.0.1:8000` and try chatting: *"Can you check my unread
   emails?"*, *"Log my hours for today"*, and *"What can you help me with?"*.
3. Compare the trace for a user chat run vs. a quick-trigger run.
4. Set `SCHEDULER_ENABLED=true` in `.env`, restart, and verify the scheduler
   badge displays `email_jobs_morning` (weekdays 09:00) and `jira_hours_eod`
   (weekdays 17:30) with upcoming run times.
5. Read [integrations.md](./integrations.md) when you're ready to swap in real
   Gmail or Jira Cloud adapters.

---

## Quick Command Reference

No local Python or `uv` installation is required — everything runs inside Docker Compose:

```bash
# Build and start the web dashboard & API (with live reload)
docker compose up --build

# Run linter and tests inside the container
docker compose run --rm app ruff check personal_agent tests
docker compose run --rm app pytest -v

# Stop containers (persistent SQLite checkpoints & runtime config remain in the agent_data volume)
docker compose down
```

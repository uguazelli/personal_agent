# PersonalAgent Learning Guide

This project is structured so you can learn **LangGraph** incrementally while
building a useful personal assistant: email & job triage, daily Jira worklog
planning, human-in-the-loop (HITL) approvals, multi-model routing via OpenRouter,
and scheduled background runs.

## Milestone Map

| Milestone | Files to Study | Core Concepts |
| --- | --- | --- |
| **1. Foundations & Multi-Model Config** | `config/models.yaml`, `config/profile.yaml`, `src/config/settings.py`, `src/config/models.py`, `src/integrations/base.py`, `src/integrations/mock.py` | Typed settings, Protocol-based adapters, per-role LLM routing (`openrouter`), safe local state |
| **2. State & Reducers** | `src/state.py` | `TypedDict` state schemas, `Annotated` reducers (`add_messages`, append-only `trace`) |
| **3. Subgraphs & Conditional Edges** | `src/graphs/email_jobs_graph.py`, `src/graphs/jira_graph.py` | Focused nodes, structured outputs, deterministic Python guardrails, conditional branching |
| **4. Human-in-the-Loop & Checkpointing** | `src/graphs/email_jobs_graph.py`, `src/graphs/jira_graph.py`, `src/runner.py` | `interrupt()`, `Command(resume=...)`, `AsyncSqliteSaver`, thread IDs, resuming across restarts |
| **5. Supervisor, API, Scheduler & UI** | `src/graphs/supervisor.py`, `src/scheduler.py`, `src/api/app.py`, `src/api/static/index.html` | Multi-agent routing, APScheduler cron triggers, FastAPI lifecycle, approval inbox dashboard |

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
3. Inspect `src/config/models.py` and trace how `get_llm("writer")` returns a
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
1. Read `src/state.py` and identify which fields overwrite vs. append.
2. Notice why storing plain JSON-serializable dicts in state matters when
   checkpointing to SQLite.

---

## Milestone 3: Subgraphs, Structured Outputs & Guardrails

**Concept:** Break workflows into small, single-purpose subgraphs where LLMs
handle judgment calls and plain Python handles validation.

- **Email & Jobs subgraph** (`email_jobs_graph.py`):
  `fetch_items -> triage_and_score -> (conditional) draft_actions -> human_review -> execute_actions`
- **Jira Hours subgraph** (`jira_graph.py`):
  `fetch_jira_context -> propose_worklogs -> validate_proposal -> human_review -> submit_worklogs`

Notice that `validate_proposal` is **100% deterministic Python**—never rely on
an LLM alone to enforce business rules like "no negative hours" or "issue key
must exist".

**Hands-on exercises:**
1. Run `docker compose run --rm app pytest -v tests/test_graphs.py` and read how stub LLMs test the
   entire graph with zero API calls or network cost.
2. Add a new mock email in `src/integrations/mock.py` (or edit
   `data/mock_state.json`) and run **"Check Emails & Jobs"** from the UI to see
   whether `triage_and_score` classifies it as `ignore`, `reply`, or `job_lead`.
3. Add a custom validation rule in `validate_proposal` (e.g., warning if any
   single ticket receives more than 6 hours in a day).

---

## Milestone 4: Human-in-the-Loop (`interrupt()`) & Checkpointing

**Concept:** Calling `interrupt(payload)` pauses graph execution mid-node and
persists the full state to SQLite via `AsyncSqliteSaver`. Later—even after a
server restart—calling `Command(resume=decision)` resumes the graph at the exact
same point, passing `decision` back as the return value of `interrupt()`.

**Hands-on exercises:**
1. Trigger **Fill Jira Hours**, watch the run enter `waiting_approval`, and
   inspect `data/checkpoints.db`.
2. Restart the FastAPI server while the run is paused. Reload the UI—the paused
   approval card should still be there!
3. Edit an hour value in the Approval Inbox, click **Approve & Log**, and verify
   the Mock State & Action Log records your edited hours (not the original draft).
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
5. Read `src/integrations/README.md` when you're ready to swap in real Gmail or
   Jira Cloud adapters.

---

## Quick Command Reference

No local Python or `uv` installation is required — everything runs inside Docker Compose:

```bash
# Build and start the web dashboard & API (with live reload)
docker compose up --build

# Run linter and tests inside the container
docker compose run --rm app ruff check src tests
docker compose run --rm app pytest -v

# Stop containers (persistent SQLite & mock data remain in the agent_data volume)
docker compose down
```

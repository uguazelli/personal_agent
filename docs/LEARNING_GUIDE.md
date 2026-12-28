# PersonalAgent Learning Guide

This repository is intentionally trimmed down to a single, clear workflow —
**`email_job_watch` + Telegram** — so you can study every piece of a real
LangGraph application without getting lost in extra graphs or boilerplate.

## Milestone Map

| Milestone | Files to Study | Core Concepts |
| --- | --- | --- |
| **1. Config & Multi-Model Routing** | `config/models.yaml`, `config/profile.yaml`, `personal_agent/config/settings.py`, `personal_agent/config/models.py` | Typed settings, YAML profile loading, role-based LLM routing (`triage` via OpenRouter), structured output helper |
| **2. Adapter Protocol & IMAP** | `personal_agent/integrations/base.py`, `personal_agent/integrations/unconfigured.py`, `personal_agent/integrations/imap_email.py` | `@runtime_checkable` `Protocol`, safe unconfigured defaults, read-only stdlib `imaplib` client |
| **3. State & Reducers** | `personal_agent/state.py` | `TypedDict` state schema (`EmailJobWatchState`), `Annotated` reducers (`add_messages`, deduplicating `append_trace`) |
| **4. Graph Nodes & Wiring** | `personal_agent/graphs/email_job_watch/nodes.py`, `personal_agent/graphs/email_job_watch/graph.py` | Frozen `Deps` dataclass, top-level nodes, cost-aware LLM skip, Pydantic structured output, conditional edge to `END` |
| **5. Persistence, Scheduler & Telegram** | `personal_agent/runner.py`, `personal_agent/scheduler.py`, `personal_agent/telegram_bot.py`, `personal_agent/api/app.py`, `personal_agent/studio.py` | `AsyncSqliteSaver`, SQLite `notified_emails` deduplication, APScheduler cron (`0 7,11,16 * * *`), silent-when-empty Telegram HTML alerts, LangGraph Studio |

---

## Milestone 1: Config & Multi-Model Routing

**Concept:** Route LLM calls by *role* instead of hard-coding model names inside
nodes. Today only one role exists (`triage`), keeping the mapping obvious.

**Hands-on exercises:**
1. Inspect `config/models.yaml` and `personal_agent/config/models.py`.
2. Trace how `get_llm("triage")` builds a `ChatOpenAI` pointing at
   `https://openrouter.ai/api/v1`.
3. Look at `invoke_structured()` to see how production models use
   `.with_structured_output()` while offline tests fall back to JSON parsing.

---

## Milestone 2: Adapter Protocol & Read-Only IMAP

**Concept:** Graph nodes depend only on the `EmailClient` `Protocol`
(`list_unread()`). When IMAP credentials are missing, `UnconfiguredEmailClient`
returns `[]` so scheduled runs stay quiet; tests inject `FakeEmailClient`.

**Hands-on exercises:**
1. Read `personal_agent/integrations/base.py` and `unconfigured.py`.
2. Read `personal_agent/integrations/imap_email.py` and notice how it opens the
   mailbox with `readonly=True` and uses `BODY.PEEK[]` so it never marks emails
   read.

---

## Milestone 3: State & Reducers

**Concept:** Every node takes `EmailJobWatchState` and returns a partial dict.
Reducers control how updates merge:
- Plain keys overwrite (`emails`, `unseen_emails`, `opportunities`, `should_notify`, `assistant_message`).
- `messages` uses `add_messages`.
- `trace` uses `append_trace` to accumulate node execution summaries.

**Hands-on exercises:**
1. Open `personal_agent/state.py` and match each field to the node that writes it.
2. Notice every field is plain JSON-serializable data so SQLite checkpointing works cleanly.

---

## Milestone 4: Graph Nodes & Wiring (`email_job_watch`)

**Concept:** Separate node logic (`nodes.py`) from graph wiring (`graph.py`) so
you can read the entire topology on one screen:

```text
START -> fetch_unread -> filter_seen -> classify_opportunities
                                           ├── (opportunities found) -> format_notification -> END
                                           └── (empty / non-job)     -> END
```

**Hands-on exercises:**
1. Read `personal_agent/graphs/email_job_watch/graph.py` top to bottom.
2. Run `docker compose run --rm app pytest -v tests/test_email_job_watch.py` and
   trace how `filter_seen` + the empty check prevent redundant LLM calls.
3. Experiment with `JOB_WATCH_PROMPT` in `nodes.py` or `config/profile.yaml`.

---

## Milestone 5: Persistence, Scheduler, Telegram & Studio

**Concept:** One compiled graph powers three entry points:
- **APScheduler** (`email_job_watch_3x`: daily 07:00, 11:00, 16:00)
- **Telegram** (`/scan_job_emails` on demand + silent-when-empty HTML alerts)
- **FastAPI / LangGraph Studio** (`POST /api/trigger/email_job_watch`, `GET /api/runs`, and visual graph debugging on port `2024`)

**Hands-on exercises:**
1. Start the stack with `docker compose up --build --watch`.
2. Open LangGraph Studio at `https://smith.langchain.com/studio/?baseUrl=http://127.0.0.1:2024`
   and inspect the `email_job_watch` graph step by step.
3. Trigger `POST http://127.0.0.1:8000/api/trigger/email_job_watch` or run
   `/scan_job_emails` in Telegram, then trigger it again to watch `notified_emails`
   deduplication skip the LLM call.
4. Read [integrations.md](./integrations.md) when you're ready to swap in a
   different email source or expand into new graphs later.

---

## Quick Command Reference

No local Python or `uv` installation is required — everything runs inside Docker Compose:

```bash
# Build and start API + Studio (with watch reload)
docker compose up --build --watch

# Run linter and tests inside the container
docker compose run --rm app ruff check personal_agent tests
docker compose run --rm app pytest -v

# Stop containers (persistent SQLite checkpoints & runtime config remain in the agent_data volume)
docker compose down
```

# Personal Agent — Email Job Watch (LangGraph Learning Project)

A focused **LangGraph Email Job Opportunity Watcher** running strictly inside **Docker Compose** (zero local Python installs or caches), built primarily for **learning agent architecture**:
- Read-only IMAP inbox scanning (`ImapEmailClient` behind the `EmailClient` `Protocol`)
- Cost-aware deduplication in SQLite (`notified_emails`) — skips the LLM when no unseen emails exist
- Multi-model routing via **OpenRouter** (`config/models.yaml`, `triage` role)
- Scheduled 3x/day checks via APScheduler (`0 7,11,16 * * *`)
- Silent-when-empty **Telegram** HTML alerts (`/scan_job_emails` + fail-closed allowlist)
- FastAPI JSON API & **LangGraph Studio** via `langgraph dev` (port `2024`)

## Quick Start (Docker Compose Only)

```bash
cp .env.example .env
# Add your OPENROUTER_API_KEY, IMAP_*, and TELEGRAM_* settings to .env

docker compose up --build --watch
```

Docker Compose Watch automatically reloads Python changes (`uvicorn --reload`), syncs/restarts on `config/` YAML changes, and rebuilds the image when `pyproject.toml`, `uv.lock`, or `Dockerfile` changes.

## URLs

- **LangGraph Studio (visual debugger):** [https://smith.langchain.com/studio/?baseUrl=http://127.0.0.1:2024](https://smith.langchain.com/studio/?baseUrl=http://127.0.0.1:2024)
- **LangGraph Server health check:** [http://127.0.0.1:2024/ok](http://127.0.0.1:2024/ok)
- **FastAPI OpenAPI docs (runs, trigger, webhook, scheduler):** [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
- **FastAPI discovery JSON:** [http://127.0.0.1:8000/](http://127.0.0.1:8000/)

## Development & Verification

```bash
docker compose build
docker compose run --rm app ruff check personal_agent tests
docker compose run --rm app pytest -v
docker compose down
```

Optional full Docker-backed IntelliSense in VS Code: run `Cmd+Shift+P` → **Dev Containers: Reopen in Container**.

## Key Docs & Conventions
- [AGENTS.md](AGENTS.md) — rules for coding agents (Docker-only, spec workflow, living skill)
- [docs/LEARNING_GUIDE.md](docs/LEARNING_GUIDE.md) — step-by-step roadmap for studying `email_job_watch`
- [docs/integrations.md](docs/integrations.md) — `EmailClient` protocol & swapping email adapters
- [specs/](specs/) — spec-driven feature history (`TEMPLATE.md`, `001`–`010`)
- [skills/LangGraph-init/SKILL.md](skills/LangGraph-init/SKILL.md) — reusable evolving project-standard skill

# Personal Agent (LangGraph Learning Project)

A **LangGraph Personal Agent** running strictly inside **Docker Compose** (zero local Python installs or caches), built primarily for **learning agent architecture**:
- Email triage & job application drafting
- Jira daily worklog proposals with deterministic Python guardrails
- Multi-model routing via **OpenRouter** (`config/models.yaml`)
- **Human-in-the-Loop (HITL)** approvals via LangGraph `interrupt()` before every external write
- FastAPI JSON API, APScheduler weekday cron runs, and optional Telegram bot
- **LangGraph Studio** & **Agent Chat UI** via `langgraph dev` (port `2024`)

## Quick Start (Docker Compose Only)

```bash
cp .env.example .env
# Add your OPENROUTER_API_KEY to .env

docker compose up --build --watch
```

Docker Compose Watch automatically reloads Python changes (`uvicorn --reload`), syncs/restarts on `config/` YAML changes, and rebuilds the image when `pyproject.toml`, `uv.lock`, or `Dockerfile` changes.

## URLs

- **LangGraph Studio (visual debugger & HITL `interrupt()`):** [https://smith.langchain.com/studio/?baseUrl=http://127.0.0.1:2024](https://smith.langchain.com/studio/?baseUrl=http://127.0.0.1:2024)
- **Agent Chat UI (chat-first, no account required):** [https://agentchat.vercel.app/](https://agentchat.vercel.app/) — connect to `http://127.0.0.1:2024` (graph ID: `supervisor`)
- **LangGraph Server health check:** [http://127.0.0.1:2024/ok](http://127.0.0.1:2024/ok)
- **FastAPI OpenAPI docs (chat, runs, triggers, webhooks):** [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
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
- [docs/LEARNING_GUIDE.md](docs/LEARNING_GUIDE.md) — 5-milestone hands-on LangGraph roadmap
- [docs/integrations.md](docs/integrations.md) — swapping mock adapters for real Gmail / Jira Cloud APIs
- [specs/](specs/) — spec-driven feature history (`TEMPLATE.md`, `001-project-organization-and-skill.md`)
- [skills/LangGraph-init/SKILL.md](skills/LangGraph-init/SKILL.md) — reusable evolving project-standard skill

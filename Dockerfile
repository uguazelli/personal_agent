FROM python:3.11-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --dev --no-install-project

COPY langgraph.json ./
COPY config/ ./config/
COPY personal_agent/ ./personal_agent/
COPY tests/ ./tests/

RUN mkdir -p /app/data

EXPOSE 8000

CMD ["uvicorn", "personal_agent.api.app:app", "--host", "0.0.0.0", "--port", "8000"]

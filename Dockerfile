FROM python:3.13-slim AS base
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy PYTHONDONTWRITEBYTECODE=1 PATH="/app/.venv/bin:$PATH"
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src/ src/
RUN uv sync --locked --no-dev && useradd --create-home agent

FROM base AS test
RUN uv sync --locked
COPY tests/ tests/
COPY .env.example ./
USER agent
CMD ["python","-m","pytest","-q","-p","no:cacheprovider"]

FROM base AS api
USER agent
EXPOSE 8000
CMD ["uvicorn","mini_agent.main:app","--host","0.0.0.0","--port","8000"]

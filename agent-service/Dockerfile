FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.8 /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev
USER nobody
EXPOSE 8000
CMD [".venv/bin/uvicorn", "kohra_agent.api:app", "--host", "0.0.0.0", "--port", "8000"]

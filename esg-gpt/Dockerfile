# ESG-GPT API (FastAPI + LangGraph). ADR 401: it does NOT get the Docker socket;
# generated code runs through the executor service (deploy/executor/).
#
# Two stages (2026-12-15). The single-stage image kept uv's download cache inside
# the dependency layer: 3.3 GB for a 1.8 GB virtualenv. The builder installs with
# the cache in a BuildKit cache mount, which never enters an image, and the final
# image gets only the finished .venv, without uv itself.

FROM python:3.12-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.11.28 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

FROM python:3.12-slim
ENV PATH="/app/.venv/bin:$PATH" \
    HF_HOME=/app/.cache/huggingface
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY pyproject.toml uv.lock .python-version ./
COPY src/ src/
COPY scripts/ scripts/
COPY migrations/ migrations/
COPY alembic.ini ./

# Unprivileged; the HuggingFace cache (reranker model) is a volume it owns.
RUN useradd --uid 1000 --create-home app && mkdir -p "$HF_HOME" && chown -R app /app/.cache
USER app

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=3)"]
CMD ["uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", "8000"]

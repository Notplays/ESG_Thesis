.PHONY: dev test test-integration evals lint check-env ingest migrate

dev:
	uv run uvicorn src.api.main:app --reload --port 8000

check-env:
	uv run python scripts/check_env.py

test:
	uv run pytest tests/unit -q

test-integration:
	uv run pytest tests/integration -q -m integration

evals:
	uv run pytest evals/ci -q

lint:
	uv run ruff check src tests && uv run ruff format --check src tests

migrate:
	uv run alembic upgrade head

ingest:
	uv run python -m src.ingestion.run

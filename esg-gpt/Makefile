.PHONY: dev test test-integration evals lint check-env ingest migrate

dev:
	uv run --env-file .env uvicorn src.api.main:app --reload --port 8000

check-env:
	uv run --env-file .env python scripts/check_env.py

test:
	uv run pytest tests/unit -q

test-integration:
	uv run --env-file .env pytest tests/integration -q -m integration

evals:
	uv run --env-file .env pytest evals/ci -q

lint:
	uv run ruff check src tests && uv run ruff format --check src tests

migrate:
	uv run --env-file .env alembic upgrade head

ingest:
	uv run --env-file .env python -m src.ingestion.run

.PHONY: dev test test-integration evals lint check-env ingest migrate sandbox-image

dev:
	# --host 0.0.0.0: o container do OpenWebUI precisa de alcançar isto via
	# host.docker.internal (extra_hosts no docker-compose.yml) — 127.0.0.1
	# do host não é visível de dentro de um container. Porta 8000 continua
	# bloqueada externamente pelo UFW (só 22/80/443 permitidos).
	uv run --env-file .env uvicorn src.api.main:app --reload --host 0.0.0.0 --port 8000

check-env:
	uv run --env-file .env python scripts/check_env.py

test:
	uv run pytest tests/unit -q

test-integration:
	uv run --env-file .env pytest tests/integration -q -m integration

evals:
	PYTHONPATH=. uv run --env-file .env pytest evals/ci -q

lint:
	uv run ruff check src tests && uv run ruff format --check src tests

migrate:
	uv run --env-file .env alembic upgrade head

ingest:
	uv run --env-file .env python -m src.ingestion.run

sandbox-image:
	# src/tools/sandbox.py assume esg-gpt-sandbox:latest já construída
	# localmente — --network none no run() impede fazer isto em runtime.
	docker build -t esg-gpt-sandbox deploy/sandbox

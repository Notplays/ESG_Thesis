.PHONY: dev test test-integration evals lint check-env ingest migrate sandbox-image nltk-data

dev:
	# A API do compose (ADR 401) ocupa a porta 8000 no gateway: `docker compose
	# stop api` antes, e `docker compose start api` depois.
	# --host 0.0.0.0: o container do OpenWebUI precisa de alcançar isto via
	# host.docker.internal (extra_hosts no docker-compose.yml) — 127.0.0.1
	# do host não é visível de dentro de um container. Porta 8000 continua
	# bloqueada externamente pelo UFW (só 22/80/443 permitidos).
	uv run --env-file .env uvicorn src.api.main:app --reload --host 0.0.0.0 --port 8000

check-env:
	uv run --env-file .env python scripts/check_env.py

# Os corpora que o divisor de frases do LlamaIndex precisa. NÃO vêm com o
# pacote: a nltk 3.10.3 tolerava a ausência e a 3.10.4 — a versão que fecha a
# PYSEC-2026-3740 — deixou de tolerar, e o chunker da ingestão passou a
# estourar com LookupError. Idempotente, e por isso seguro no CI e antes dos
# testes.
#
# Em `.venv/nltk_data` de propósito, e não em ~/nltk_data: o ambiente é o do
# projeto, e assim um `uv sync` novo numa máquina limpa precisa de uma ordem só.
nltk-data:
	uv run python -m nltk.downloader -d .venv/nltk_data stopwords punkt_tab

test: nltk-data
	uv run pytest tests/unit -q

test-integration:
	uv run --env-file .env pytest tests/integration -q -m integration

evals:
	PYTHONPATH=. uv run --env-file .env pytest evals/ci -q

lint:
	uv run ruff check src tests && uv run ruff format --check src tests

migrate:
	uv run --env-file .env alembic upgrade head

ingest: nltk-data
	uv run --env-file .env python -m src.ingestion.run

sandbox-image:
	# src/tools/sandbox.py assume esg-gpt-sandbox:latest já construída
	# localmente — --network none no run() impede fazer isto em runtime.
	docker build -t esg-gpt-sandbox deploy/sandbox

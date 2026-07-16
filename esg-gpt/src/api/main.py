"""FastAPI entrypoint. Fase 1.1 (IMPLEMENTATION_PLAN.md).

Esqueleto: /health/live e /health/ready ainda por implementar (devem
verificar Postgres/Redis/Qdrant — ver scripts/check_env.py para o padrão
de ligação). Validação de API key (§5.3, ADR 3 — docs/decisions.md), rate
limiting (slowapi+Redis) e o middleware X-Request-ID entram nesta fase também.

Logging (Fase 1.3) é configurado aqui, no entrypoint — o resto do código
só faz `logging.getLogger(__name__)` e herda o formatter JSON.
"""

import logging

from fastapi import FastAPI

from src.api.logging_config import configure_logging

configure_logging()
logger = logging.getLogger(__name__)

app = FastAPI(title="ESG-GPT")
logger.info("app_startup", extra={"title": app.title})


@app.get("/health/live")
async def health_live() -> dict[str, str]:
    raise NotImplementedError("Fase 1: liveness probe")


@app.get("/health/ready")
async def health_ready() -> dict[str, str]:
    raise NotImplementedError("Fase 1: readiness probe (postgres/redis/qdrant)")

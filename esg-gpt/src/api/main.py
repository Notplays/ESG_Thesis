"""FastAPI entrypoint. Fase 1.1 (IMPLEMENTATION_PLAN.md).

/health/live e /health/ready em src/api/health.py. Validação de API key
(§5.3, ADR 3 — docs/decisions.md), rate limiting (slowapi+Redis) e o
middleware X-Request-ID entram nesta fase também.

Logging (Fase 1.3) é configurado aqui, no entrypoint — o resto do código
só faz `logging.getLogger(__name__)` e herda o formatter JSON.
"""

import logging

from fastapi import FastAPI

from src.api.health import router as health_router
from src.api.logging_config import configure_logging

configure_logging()
logger = logging.getLogger(__name__)

app = FastAPI(title="ESG-GPT")
app.include_router(health_router)
logger.info("app_startup", extra={"title": app.title})

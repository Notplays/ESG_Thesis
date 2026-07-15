"""FastAPI entrypoint. Fase 1.1 (IMPLEMENTATION_PLAN.md).

Esqueleto: /health/live e /health/ready ainda por implementar (devem
verificar Postgres/Redis/Qdrant — ver scripts/check_env.py para o padrão
de ligação). Validação de API key (§5.3, ADR 3 — docs/decisions.md), rate
limiting (slowapi+Redis) e o middleware X-Request-ID entram nesta fase também.
"""

from fastapi import FastAPI

app = FastAPI(title="ESG-GPT")


@app.get("/health/live")
async def health_live() -> dict[str, str]:
    raise NotImplementedError("Fase 1: liveness probe")


@app.get("/health/ready")
async def health_ready() -> dict[str, str]:
    raise NotImplementedError("Fase 1: readiness probe (postgres/redis/qdrant)")

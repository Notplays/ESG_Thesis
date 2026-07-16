"""FastAPI entrypoint. Fase 1 (IMPLEMENTATION_PLAN.md).

/health/live e /health/ready em src/api/health.py. API key validation
(src/api/auth.py, §5.3 ADR 3), rate limiting (src/api/rate_limit.py,
slowapi+Redis) e o middleware X-Request-ID (src/api/middleware.py) — Fase
1.4/1.5.

Logging (Fase 1.3) é configurado aqui, no entrypoint — o resto do código
só faz `logging.getLogger(__name__)` e herda o formatter JSON.

/v1/whoami é o endpoint mínimo que prova auth+rate-limit end-to-end antes
de existir qualquer rota de negócio real (cliente World Bank é Fase 1.6).
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from src.api.auth import get_current_user, refresh_user_cache, sync_users_from_env
from src.api.health import router as health_router
from src.api.logging_config import configure_logging
from src.api.middleware import RequestIDMiddleware
from src.api.rate_limit import DEFAULT_RATE_LIMIT, limiter
from src.models.db import User

configure_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    await sync_users_from_env()
    await refresh_user_cache()
    logger.info("api_keys_synced")
    yield


app = FastAPI(title="ESG-GPT", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(RequestIDMiddleware)
app.include_router(health_router)
logger.info("app_startup", extra={"title": app.title})


@app.get("/v1/whoami")
@limiter.limit(DEFAULT_RATE_LIMIT)
async def whoami(request: Request, user: User = Depends(get_current_user)) -> dict[str, str]:
    return {"user_id": user.user_id, "role": user.role}

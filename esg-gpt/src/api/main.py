"""FastAPI entrypoint.

/health/live and /health/ready live in src/api/health.py. API key
validation (src/api/auth.py), rate limiting (src/api/rate_limit.py,
slowapi+Redis), and the X-Request-ID middleware (src/api/middleware.py).

Logging is configured here, at the entrypoint — the rest of the code just
calls `logging.getLogger(__name__)` and inherits the JSON formatter.
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from src.api.access import router as access_router
from src.api.auth import get_current_user, refresh_user_cache, sync_users_from_env
from src.api.chat import router as chat_router
from src.api.health import router as health_router
from src.api.logging_config import configure_logging
from src.api.middleware import RequestIDMiddleware
from src.api.rate_limit import DEFAULT_RATE_LIMIT, limiter
from src.models.db import User
from src.tools import reranker

configure_logging()

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    await sync_users_from_env()
    await refresh_user_cache()
    logger.info("api_keys_synced")
    # O modelo do reranker em segundo plano (ADR 265): carregar custa 11.3s e
    # pontuar custa 1s, pelo que a primeira pergunta interpretativa pagava uma
    # conta que nenhuma outra paga. Sem `await`: o arranque não espera, o
    # healthcheck não depende de um download do HuggingFace, e uma falha degrada
    # para o carregamento tardio — o comportamento anterior.
    tarefa = asyncio.create_task(reranker.preload())
    try:
        yield
    finally:
        # Uma tarefa de segundo plano não recolhida à saída é um aviso do
        # asyncio e um ficheiro aberto a menos no desligar.
        if not tarefa.done():
            tarefa.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await tarefa


app = FastAPI(title="ESG-GPT", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(RequestIDMiddleware)
app.include_router(health_router)
app.include_router(chat_router)
app.include_router(access_router)
logger.info("app_startup", extra={"title": app.title})


@app.get("/v1/whoami")
@limiter.limit(DEFAULT_RATE_LIMIT)
async def whoami(request: Request, user: User = Depends(get_current_user)) -> dict[str, str]:
    return {"user_id": user.user_id, "role": user.role}

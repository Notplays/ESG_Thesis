"""Health check routes. Fase 1.1 (IMPLEMENTATION_PLAN.md).

/health/live: liveness — the process can handle a request at all, no
external dependency touched. A restart-worthy failure looks like this
endpoint hanging or the process being dead, never a 200 with a bad body.

/health/ready: readiness — Postgres/Redis/Qdrant reachable. Same three
connections scripts/check_env.py verifies (Fase 0 gate), but async (this
runs inside FastAPI's event loop, a blocking call here would stall every
other in-flight request) and returning a structured per-service status
instead of exiting the process.

DATABASE_URL/REDIS_URL/QDRANT_URL are read directly from os.environ here,
matching scripts/check_env.py — a dedicated pydantic-settings module is
premature for 3 vars used by one router; revisit once Fase 1.4-1.6 need
more config (Groq/Foundry keys, API keys) in more than one place.
"""

import logging
import os

import httpx
import redis.asyncio as redis_asyncio
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/health/live")
async def health_live() -> dict[str, str]:
    return {"status": "ok"}


async def _check_postgres() -> str:
    engine = create_async_engine(os.environ["DATABASE_URL"])
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return "ok"
    except Exception as exc:
        return f"FAIL: {exc}"
    finally:
        await engine.dispose()


async def _check_redis() -> str:
    client = redis_asyncio.from_url(os.environ["REDIS_URL"])
    try:
        await client.ping()
        return "ok"
    except Exception as exc:
        return f"FAIL: {exc}"
    finally:
        await client.aclose()


async def _check_qdrant() -> str:
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.get(os.environ["QDRANT_URL"] + "/collections")
            resp.raise_for_status()
        return "ok"
    except Exception as exc:
        return f"FAIL: {exc}"


@router.get("/health/ready")
async def health_ready() -> JSONResponse:
    checks = {
        "postgres": await _check_postgres(),
        "redis": await _check_redis(),
        "qdrant": await _check_qdrant(),
    }
    ready = all(v == "ok" for v in checks.values())
    if not ready:
        logger.warning("health_ready_degraded", extra={"checks": checks})
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"status": "ok" if ready else "degraded", "checks": checks},
    )

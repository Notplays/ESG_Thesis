"""Unit tests for src/api/health.py (Fase 1.1, IMPLEMENTATION_PLAN.md).

Mocks the three service checks — real Postgres/Redis/Qdrant connections are
a Fase 3 testcontainers concern (IMPLEMENTATION_PLAN.md), not unit scope.
"""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from src.api.health import router


@pytest.fixture
def app() -> FastAPI:
    test_app = FastAPI()
    test_app.include_router(router)
    return test_app


async def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.mark.asyncio
async def test_health_live_never_touches_dependencies(app: FastAPI) -> None:
    async with await _client(app) as client:
        resp = await client.get("/health/live")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_health_ready_ok_when_all_services_up(app: FastAPI) -> None:
    with (
        patch("src.api.health._check_postgres", AsyncMock(return_value="ok")),
        patch("src.api.health._check_redis", AsyncMock(return_value="ok")),
        patch("src.api.health._check_qdrant", AsyncMock(return_value="ok")),
    ):
        async with await _client(app) as client:
            resp = await client.get("/health/ready")
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ok",
        "checks": {"postgres": "ok", "redis": "ok", "qdrant": "ok"},
    }


@pytest.mark.asyncio
async def test_health_ready_returns_503_when_one_service_down(app: FastAPI) -> None:
    with (
        patch("src.api.health._check_postgres", AsyncMock(return_value="ok")),
        patch(
            "src.api.health._check_redis",
            AsyncMock(return_value="FAIL: Connection refused"),
        ),
        patch("src.api.health._check_qdrant", AsyncMock(return_value="ok")),
    ):
        async with await _client(app) as client:
            resp = await client.get("/health/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["checks"]["redis"] == "FAIL: Connection refused"
    assert body["checks"]["postgres"] == "ok"

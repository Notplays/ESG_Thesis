"""Unit tests for src/api/lookup.py (Fase 1.4, IMPLEMENTATION_PLAN.md).

Mocks get_current_user (FastAPI dependency override) and get_cached_or_fetch
— real Postgres/Redis/API calls are exercised live, not in this unit suite.

@limiter.limit(...) on the /v1/lookup route binds to the real, Redis-backed
`limiter` from src.api.rate_limit at import time — setting
test_app.state.limiter to something else does NOT change what the
decorator actually checks (confirmed against the installed slowapi source;
it calls self._check_request_limit, not request.app.state.limiter).
Passed locally only because the VPS always has a real Redis on
127.0.0.1:6379; failed in CI (no Redis service) with
redis.exceptions.ConnectionError. Fix: toggle the real limiter's own
`enabled` flag off for the duration of these tests instead.
"""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from src.api.auth import get_current_user
from src.api.lookup import router
from src.api.rate_limit import limiter
from src.models.db import User
from src.tools.worldbank import WorldBankAPIError


@pytest.fixture
def app() -> FastAPI:
    test_app = FastAPI()
    test_app.state.limiter = limiter
    test_app.include_router(router)
    test_app.dependency_overrides[get_current_user] = lambda: User(
        user_id="user", role="user", api_key_hash="irrelevant"
    )
    with patch.object(limiter, "enabled", False):
        yield test_app
    test_app.dependency_overrides.clear()


async def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.mark.asyncio
async def test_lookup_returns_data_on_success(app: FastAPI) -> None:
    fake_result = {
        "indicator_code": "SP.POP.TOTL",
        "country_code": "BR",
        "values": {"2021": 209550294},
        "coverage_ratio": 1.0,
        "first_year": 2021,
        "last_year": 2021,
        "cache_hit": True,
        "data_snapshot_id": "some-id",
    }
    with patch("src.api.lookup.get_cached_or_fetch", AsyncMock(return_value=fake_result)):
        async with await _client(app) as client:
            resp = await client.post(
                "/v1/lookup", json={"indicator_code": "SP.POP.TOTL", "country_code": "BR"}
            )
    assert resp.status_code == 200
    assert resp.json() == fake_result


@pytest.mark.asyncio
async def test_lookup_returns_422_for_unresolvable_indicator(app: FastAPI) -> None:
    with patch(
        "src.api.lookup.get_cached_or_fetch",
        AsyncMock(side_effect=WorldBankAPIError("archived")),
    ):
        async with await _client(app) as client:
            resp = await client.post(
                "/v1/lookup", json={"indicator_code": "EN.ATM.CO2E.PC", "country_code": "BR"}
            )
    assert resp.status_code == 422
    assert "archived" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_lookup_returns_502_on_timeout(app: FastAPI) -> None:
    with patch(
        "src.api.lookup.get_cached_or_fetch",
        AsyncMock(side_effect=TimeoutError("unreachable")),
    ):
        async with await _client(app) as client:
            resp = await client.post(
                "/v1/lookup", json={"indicator_code": "SP.POP.TOTL", "country_code": "BR"}
            )
    assert resp.status_code == 502

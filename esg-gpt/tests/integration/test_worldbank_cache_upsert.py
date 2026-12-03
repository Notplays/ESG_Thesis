"""ADR 393: two requests that miss the cache together both write the same key.

Against the real dev Postgres, like the other integration tests here: the
point is the ON CONFLICT clause, which a mocked session cannot prove."""

import asyncio
import uuid
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import delete, select

from src.api.db import get_redis, get_session_factory
from src.models.db import ApiCache, DataSnapshot
from src.tools import worldbank


@pytest.mark.asyncio
async def test_two_concurrent_misses_on_one_key_both_succeed(monkeypatch):
    monkeypatch.setenv("CACHE_ENABLED", "true")
    indicador = f"TEST.{uuid.uuid4().hex[:8]}"
    dados = {
        "indicator_code": indicador,
        "country_code": "PRT",
        "values": {"2021": 1.0},
        "coverage_ratio": 1.0,
        "first_year": 2021,
        "last_year": 2021,
    }

    async def api_lenta(*_args, **_kwargs):
        await asyncio.sleep(0.05)  # both requests miss before either writes
        return dict(dados)

    chave = worldbank._cache_key(indicador, "PRT", None)
    try:
        with patch.object(worldbank, "fetch_indicator", AsyncMock(side_effect=api_lenta)):
            primeiro, segundo = await asyncio.gather(
                worldbank.get_cached_or_fetch(indicador, "PRT"),
                worldbank.get_cached_or_fetch(indicador, "PRT"),
            )

        async with get_session_factory()() as session:
            linha = await session.scalar(select(ApiCache).where(ApiCache.cache_key == chave))
        assert linha is not None
        assert linha.response["data_snapshot_id"] in {
            primeiro["data_snapshot_id"],
            segundo["data_snapshot_id"],
        }
    finally:
        async with get_session_factory()() as session:
            await session.execute(delete(ApiCache).where(ApiCache.cache_key == chave))
            await session.execute(
                delete(DataSnapshot).where(DataSnapshot.indicator_code == indicador)
            )
            await session.commit()
        await get_redis().delete(chave)

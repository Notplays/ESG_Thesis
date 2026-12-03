"""ADR 393: two requests right after startup must share one pool."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.tools import checkpointer as cp


@pytest.mark.asyncio
async def test_concurrent_first_calls_open_a_single_pool(monkeypatch):
    monkeypatch.setattr(cp, "_checkpointer", None)
    monkeypatch.setattr(cp, "_pool", None)
    monkeypatch.setattr(cp, "_criacao", asyncio.Lock())
    pools: list[MagicMock] = []

    def novo_pool(**_kwargs):
        pool = MagicMock()

        async def abrir():
            await asyncio.sleep(0)  # lets the other request run in between

        pool.open = abrir
        pools.append(pool)
        return pool

    saver = MagicMock()
    saver.setup = AsyncMock()
    with (
        patch.object(cp, "AsyncConnectionPool", side_effect=novo_pool),
        patch.object(cp, "AsyncPostgresSaver", return_value=saver),
        patch.object(cp, "_conninfo", return_value="postgresql://x"),
    ):
        primeiro, segundo = await asyncio.gather(cp.get_checkpointer(), cp.get_checkpointer())

    assert len(pools) == 1
    assert primeiro is segundo

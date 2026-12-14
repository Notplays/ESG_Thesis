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


@pytest.mark.asyncio
async def test_the_pool_checks_each_connection_before_handing_it_out(monkeypatch):
    """2026-12-14: depois de uma noite parado, o pool entregava ligações mortas e
    cada pergunta rebentava com "server closed the connection unexpectedly"."""
    from psycopg_pool import AsyncConnectionPool

    monkeypatch.setattr(cp, "_checkpointer", None)
    monkeypatch.setattr(cp, "_pool", None)
    monkeypatch.setattr(cp, "_criacao", asyncio.Lock())
    argumentos = {}

    def novo_pool(**kwargs):
        argumentos.update(kwargs)
        pool = MagicMock()
        pool.open = AsyncMock()
        return pool

    saver = MagicMock()
    saver.setup = AsyncMock()
    with (
        patch.object(cp, "AsyncConnectionPool", side_effect=novo_pool) as falso,
        patch.object(cp, "AsyncPostgresSaver", return_value=saver),
        patch.object(cp, "_conninfo", return_value="postgresql://x"),
    ):
        falso.check_connection = AsyncConnectionPool.check_connection
        await cp.get_checkpointer()

    assert argumentos["check"] is AsyncConnectionPool.check_connection
    assert argumentos["max_idle"] <= 600

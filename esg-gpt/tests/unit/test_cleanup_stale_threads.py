"""Unit tests for scripts/cleanup_stale_threads.py.

Mocks Postgres and the checkpointer — the SQL itself is exercised live
(see the ADR); what matters here is the wiring: which threads get
deleted, and that nothing happens when none are stale.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from scripts import cleanup_stale_threads


class _FakeSessionCM:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *args):
        pass


def _patched_session(rows):
    session = MagicMock()
    session.execute = AsyncMock(return_value=MagicMock(all=MagicMock(return_value=rows)))
    return patch.object(
        cleanup_stale_threads, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
    )


@pytest.mark.asyncio
async def test_deletes_every_stale_thread():
    checkpointer = MagicMock()
    checkpointer.adelete_thread = AsyncMock()

    with (
        _patched_session([("thread-a",), ("thread-b",)]),
        patch.object(
            cleanup_stale_threads, "get_checkpointer", AsyncMock(return_value=checkpointer)
        ),
    ):
        await cleanup_stale_threads.main()

    deleted = [c.args[0] for c in checkpointer.adelete_thread.await_args_list]
    assert deleted == ["thread-a", "thread-b"]


@pytest.mark.asyncio
async def test_never_asks_for_the_checkpointer_when_nothing_is_stale():
    """The common case on a quiet day — opening a connection pool just to
    do nothing is waste on a cron that runs daily."""
    get_checkpointer = AsyncMock()

    with (
        _patched_session([]),
        patch.object(cleanup_stale_threads, "get_checkpointer", get_checkpointer),
    ):
        await cleanup_stale_threads.main()

    get_checkpointer.assert_not_awaited()

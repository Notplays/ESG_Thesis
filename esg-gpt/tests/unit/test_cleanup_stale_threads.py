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


@pytest.mark.asyncio
async def test_prunes_the_audit_log_even_when_no_thread_is_stale():
    """Duas políticas independentes no mesmo job: a saída antecipada do
    lado das conversas não pode saltar a retenção do log."""
    session = MagicMock()
    session.execute = AsyncMock(return_value=MagicMock(all=MagicMock(return_value=[]), rowcount=12))

    with patch.object(
        cleanup_stale_threads, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
    ):
        await cleanup_stale_threads.main()

    statements = [str(c.args[0]) for c in session.execute.await_args_list]
    assert any("delete from audit_log" in s for s in statements)


@pytest.mark.asyncio
async def test_audit_window_is_far_wider_than_the_conversation_window():
    """O log guarda os resultados da avaliação e alimenta os painéis de
    análise — uma janela curta apagaria a evidência da própria tese."""
    assert cleanup_stale_threads.AUDIT_RETENTION_DAYS > cleanup_stale_threads.RETENTION_DAYS * 10


def _session_returning(rows):
    session = MagicMock()
    session.execute = AsyncMock(
        return_value=MagicMock(all=MagicMock(return_value=rows), rowcount=3)
    )
    return session


@pytest.mark.asyncio
async def test_a_stale_account_is_detached_from_its_logs_before_it_is_deleted():
    """users.user_id é chave estrangeira do audit_log e do question_trace: soltar
    primeiro, apagar depois, ou o delete falha e a promessa dos 12 meses não se cumpre."""
    session = _session_returning([("v-old",)])
    with patch.object(
        cleanup_stale_threads, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
    ):
        accounts, requests = await cleanup_stale_threads._prune_accounts(365)

    statements = [str(c.args[0]).strip() for c in session.execute.await_args_list]
    order = [
        next(i for i, s in enumerate(statements) if s.startswith(prefix))
        for prefix in (
            "update audit_log",
            "update question_trace",
            "delete from visitors",
            "delete from users",
            "delete from access_requests",
        )
    ]
    assert order == sorted(order)
    assert (accounts, requests) == (1, 3)
    assert session.execute.await_args_list[1].args[1] == {"ids": ["v-old"]}


@pytest.mark.asyncio
async def test_without_stale_accounts_only_orphan_requests_are_pruned():
    session = _session_returning([])
    with patch.object(
        cleanup_stale_threads, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
    ):
        accounts, _ = await cleanup_stale_threads._prune_accounts(365)

    statements = [str(c.args[0]) for c in session.execute.await_args_list]
    assert accounts == 0
    assert not any("delete from visitors" in s for s in statements)
    assert any("delete from access_requests" in s for s in statements)


def test_account_window_matches_the_privacy_page():
    """privacy.html promete 12 meses depois do último uso."""
    assert cleanup_stale_threads.ACCOUNT_RETENTION_DAYS == 365

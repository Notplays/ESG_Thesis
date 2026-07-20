"""Integration test for scripts/cleanup_expired_clarifications.py (Fase
2.6, IMPLEMENTATION_PLAN.md). Needs the real dev Postgres (see
tests/integration/test_checkpointer.py for why this isn't mocked).
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete

from scripts.cleanup_expired_clarifications import _find_expired_thread_ids, main
from src.agents.clarification import CLARIFICATION_TTL_SECONDS, is_clarification_expired
from src.api.db import get_session_factory
from src.models.db import AuditLog


@pytest.mark.integration
@pytest.mark.asyncio
async def test_cleanup_expires_stale_offered_thread_and_ignores_fresh_ones():
    stale_thread = f"test-stale-{uuid.uuid4()}"
    fresh_thread = f"test-fresh-{uuid.uuid4()}"
    session_factory = get_session_factory()

    try:
        async with session_factory() as session, session.begin():
            session.add(
                AuditLog(
                    trace_id=stale_thread,
                    thread_id=stale_thread,
                    event_type="clarification_offered",
                    created_at=datetime.now(UTC)
                    - timedelta(seconds=CLARIFICATION_TTL_SECONDS + 60),
                )
            )
            session.add(
                AuditLog(
                    trace_id=fresh_thread,
                    thread_id=fresh_thread,
                    event_type="clarification_offered",
                    created_at=datetime.now(UTC),
                )
            )

        expired = await _find_expired_thread_ids()
        assert stale_thread in expired
        assert fresh_thread not in expired

        await main()

        assert await is_clarification_expired(stale_thread) is False  # now "expired", not "offered"
        assert await is_clarification_expired(fresh_thread) is False  # still fresh
    finally:
        async with session_factory() as session, session.begin():
            await session.execute(
                delete(AuditLog).where(AuditLog.thread_id.in_([stale_thread, fresh_thread]))
            )

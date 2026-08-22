"""Shared async Postgres/Redis clients — one pool per process, not one per
call.

Created lazily on first use, not at import time, so importing this module
never requires DATABASE_URL/REDIS_URL to already be in the environment
(Alembic and tests build their own clients against whatever URL they need).
Health checks (src/api/health.py) only run occasionally, so a fresh client
per call was fine there; src/tools/worldbank.py's cache lookups are a hot
path and shouldn't pay connection-setup cost on every call, hence sharing
this here instead of duplicating a third ad-hoc client.
"""

import os

import redis.asyncio as redis_asyncio
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None
_redis: redis_asyncio.Redis | None = None

# Sized for this VPS, not SQLAlchemy's defaults (5 + 10 = 15, picked by the
# library, not by us). Postgres here has max_connections=100, shared with
# OpenWebUI's own database on the same server — 25 (10 + 15 overflow)
# covers the app's known internal peak (SURVEY_FETCH_CONCURRENCY=20) with
# zero pool-level queuing in the common case, while leaving most of the
# 100 free for OpenWebUI and manual/admin connections.
POOL_SIZE = 10
MAX_OVERFLOW = 15


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        # pool_pre_ping: a long-lived process (make dev) outlives Postgres
        # restarts (docker compose down/up, a container recreate) — without
        # this, SQLAlchemy hands out a dead pooled connection and the first
        # query after a restart fails with OperationalError instead of
        # transparently reconnecting.
        _engine = create_async_engine(
            os.environ["DATABASE_URL"],
            pool_pre_ping=True,
            pool_size=POOL_SIZE,
            max_overflow=MAX_OVERFLOW,
        )
    return _engine


# Postgres session maker — every DB read/write in the codebase gets its
# session from here (`async with get_session_factory()() as session`).
def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    return _session_factory


# Redis client — the hot cache layer (src/tools/worldbank.py's 24h TTL lookups).
def get_redis() -> redis_asyncio.Redis:
    global _redis
    if _redis is None:
        _redis = redis_asyncio.from_url(os.environ["REDIS_URL"])
    return _redis

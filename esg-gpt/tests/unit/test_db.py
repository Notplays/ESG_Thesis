"""Unit tests for src/api/db.py — mostly a thin wrapper around lazily-built
singletons, only the pool sizing is worth locking in with a test (a config
value chosen deliberately for this VPS, not SQLAlchemy's defaults)."""

import os
from unittest.mock import patch

import pytest

from src.api import db


@pytest.fixture(autouse=True)
def _reset_engine_cache():
    db._engine = None
    yield
    db._engine = None


def test_get_engine_uses_the_configured_pool_size():
    with patch.dict(os.environ, {"DATABASE_URL": "postgresql+psycopg://u:p@localhost/db"}):
        engine = db.get_engine()

    assert engine.pool.size() == db.POOL_SIZE
    assert engine.pool._max_overflow == db.MAX_OVERFLOW

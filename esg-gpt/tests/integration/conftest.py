"""pytest-asyncio gives each test function its own event loop by default.
src.tools.checkpointer caches AsyncPostgresSaver/AsyncConnectionPool as
module-level singletons (correct for a long-running FastAPI process — one
pool per process, not per call) but those objects hold asyncio.Lock/Task
internals bound to the loop that created them. Reusing the cached instance
from a previous test's (now-closed) loop raises "bound to a different
event loop". Force a fresh singleton per test — same fix already applied
to src.tools.llm's client cache in tests/unit/test_llm.py.

src.api.db._redis is the same pattern (module-level singleton client) —
hit for the first time across multiple tests only once Structured
Retrieval (ADR 22) started exercising get_cached_or_fetch's Redis path in
tests/integration/test_graph.py; same "Event loop is closed" failure,
same fix.
"""

import pytest

from src.api import db
from src.tools import checkpointer


@pytest.fixture(autouse=True)
def _reset_checkpointer_cache():
    checkpointer._checkpointer = None
    checkpointer._pool = None
    db._redis = None
    yield
    checkpointer._checkpointer = None
    checkpointer._pool = None
    db._redis = None

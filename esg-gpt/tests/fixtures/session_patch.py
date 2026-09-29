"""Patching the session factory where a write actually happens.

The audit row is written in `src.tools.audit` since it stopped being four
copies (ADR 178), so a test that patches only its own module's factory lets a
real connection through. This patches both at once, which is also the honest
shape: a node writes its own rows AND audit rows, through two modules."""

from contextlib import ExitStack, contextmanager
from unittest.mock import patch

from src.tools import audit


class FakeSessionCM:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *args):
        pass


@contextmanager
def patched_session_factory(module, session):
    """`module.get_session_factory` and the audit one, both returning `session`."""
    factory = lambda: FakeSessionCM(session)  # noqa: E731
    with ExitStack() as stack:
        for alvo in {module, audit}:
            if hasattr(alvo, "get_session_factory"):
                stack.enter_context(
                    patch.object(alvo, "get_session_factory", return_value=factory)
                )
        yield

"""Unit tests for src/tools/prompts.py (Fase 2.3, IMPLEMENTATION_PLAN.md).

Mocks get_session_factory (same pattern as tests/unit/test_worldbank.py) —
no real Postgres needed for this suite.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.models.db import PromptVersion
from src.tools import prompts
from src.tools.prompts import (
    LoadedPrompt,
    PromptNotFoundError,
    create_prompt_version,
    get_active_prompt,
    set_active_version,
)


class _FakeSessionCM:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *args):
        pass


def _patched_session_factory(session):
    return patch.object(
        prompts, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
    )


@pytest.mark.asyncio
async def test_get_active_prompt_returns_loaded_prompt():
    row = PromptVersion(name="contextualizer_rewrite", version="1.0.0", template="rewrite: {q}")
    session = MagicMock()
    session.scalar = AsyncMock(return_value=row)

    with _patched_session_factory(session):
        result = await get_active_prompt("contextualizer_rewrite")

    assert result == LoadedPrompt(
        name="contextualizer_rewrite", version="1.0.0", template="rewrite: {q}"
    )


@pytest.mark.asyncio
async def test_get_active_prompt_raises_when_no_active_version():
    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)

    with (
        _patched_session_factory(session),
        pytest.raises(PromptNotFoundError, match="unknown_prompt"),
    ):
        await get_active_prompt("unknown_prompt")


@pytest.mark.asyncio
async def test_create_prompt_version_deactivates_previous_when_activating():
    session = MagicMock()
    session.execute = AsyncMock()

    with _patched_session_factory(session):
        await create_prompt_version("supervisor_route", "1.1.0", "route: {q}", activate=True)

    session.execute.assert_awaited_once()  # the deactivate-previous UPDATE
    session.add.assert_called_once()
    added = session.add.call_args[0][0]
    assert added.name == "supervisor_route"
    assert added.version == "1.1.0"
    assert added.template == "route: {q}"
    assert added.is_active is True


@pytest.mark.asyncio
async def test_create_prompt_version_without_activate_skips_deactivate_update():
    session = MagicMock()
    session.execute = AsyncMock()

    with _patched_session_factory(session):
        await create_prompt_version("supervisor_route", "1.2.0-draft", "draft", activate=False)

    session.execute.assert_not_awaited()
    added = session.add.call_args[0][0]
    assert added.is_active is False


@pytest.mark.asyncio
async def test_set_active_version_flips_is_active_on_target_row():
    target = PromptVersion(
        name="supervisor_route", version="1.0.0", template="old", is_active=False
    )
    session = MagicMock()
    session.scalar = AsyncMock(return_value=target)
    session.execute = AsyncMock()

    with _patched_session_factory(session):
        await set_active_version("supervisor_route", "1.0.0")

    session.execute.assert_awaited_once()  # deactivate-all-for-name UPDATE
    assert target.is_active is True


@pytest.mark.asyncio
async def test_set_active_version_raises_for_unknown_version():
    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)

    with _patched_session_factory(session), pytest.raises(PromptNotFoundError):
        await set_active_version("supervisor_route", "9.9.9")

"""Unit tests for src/api/auth.py (Fase 1.4).

sync_users_from_env/refresh_user_cache touch the DB through a mocked async
session (no real Postgres — that's a Fase 3 testcontainers concern).
resolve_user_sync/get_current_user operate on the in-memory cache directly.
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from src.api import auth
from src.models.db import User


def _make_user(user_id: str, raw_key: str) -> User:
    return User(
        user_id=user_id,
        role=user_id,
        api_key_hash=auth._hash_key(raw_key),
    )


@pytest.fixture(autouse=True)
def _clear_cache():
    auth._cached_users.clear()
    yield
    auth._cached_users.clear()


def test_resolve_user_sync_matches_correct_key():
    auth._cached_users.append(_make_user("user", "correct-key"))
    result = auth.resolve_user_sync("correct-key")
    assert result is not None
    assert result.user_id == "user"


def test_resolve_user_sync_rejects_wrong_key():
    auth._cached_users.append(_make_user("user", "correct-key"))
    assert auth.resolve_user_sync("wrong-key") is None


def test_resolve_user_sync_empty_cache_returns_none():
    assert auth.resolve_user_sync("anything") is None


def test_resolve_user_sync_picks_the_right_user_among_several():
    auth._cached_users.append(_make_user("user", "key-a"))
    auth._cached_users.append(_make_user("jury", "key-b"))
    result = auth.resolve_user_sync("key-b")
    assert result is not None
    assert result.user_id == "jury"


@pytest.mark.asyncio
async def test_get_current_user_raises_401_when_no_credentials():
    with pytest.raises(HTTPException) as exc_info:
        await auth.get_current_user(credentials=None)
    assert exc_info.value.status_code == 401
    assert "Missing" in exc_info.value.detail


@pytest.mark.asyncio
async def test_get_current_user_raises_401_for_invalid_key():
    auth._cached_users.append(_make_user("user", "correct-key"))
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials="wrong-key")
    with pytest.raises(HTTPException) as exc_info:
        await auth.get_current_user(credentials=creds)
    assert exc_info.value.status_code == 401
    assert "Invalid" in exc_info.value.detail


@pytest.mark.asyncio
async def test_get_current_user_returns_user_for_valid_key():
    auth._cached_users.append(_make_user("jury", "jury-key"))
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials="jury-key")
    user = await auth.get_current_user(credentials=creds)
    assert user.user_id == "jury"


class _FakeSessionCM:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *args):
        pass


_NEW_KEY = "brand-new-key-nnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnn"


@pytest.mark.asyncio
async def test_sync_users_from_env_inserts_new_user(monkeypatch):
    monkeypatch.setenv("API_KEY_USER", _NEW_KEY)
    for role in ("jury", "reviewer", "experimenter"):
        monkeypatch.delenv(f"API_KEY_{role.upper()}", raising=False)

    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)  # no existing row
    session.commit = AsyncMock()

    with patch.object(auth, "get_session_factory", return_value=lambda: _FakeSessionCM(session)):
        await auth.sync_users_from_env()

    session.add.assert_called_once()
    added_user = session.add.call_args[0][0]
    assert added_user.user_id == "user"
    assert added_user.api_key_hash == auth._hash_key(_NEW_KEY)
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_sync_users_from_env_skips_rehash_when_key_unchanged(monkeypatch):
    monkeypatch.setenv("API_KEY_USER", "same-key-ssssssssssssssssssssssssssssssss")
    for role in ("jury", "reviewer", "experimenter"):
        monkeypatch.delenv(f"API_KEY_{role.upper()}", raising=False)

    existing = _make_user("user", "same-key-ssssssssssssssssssssssssssssssss")
    session = MagicMock()
    session.scalar = AsyncMock(return_value=existing)
    session.commit = AsyncMock()
    original_hash = existing.api_key_hash

    with patch.object(auth, "get_session_factory", return_value=lambda: _FakeSessionCM(session)):
        await auth.sync_users_from_env()

    session.add.assert_not_called()
    assert existing.api_key_hash == original_hash  # not re-hashed


@pytest.mark.asyncio
async def test_sync_users_from_env_refuses_a_short_key(monkeypatch):
    """A fast unsalted hash is only safe for keys nobody can guess (ADR 393)."""
    monkeypatch.setenv("API_KEY_USER", "short")
    for role in ("jury", "reviewer", "experimenter"):
        monkeypatch.delenv(f"API_KEY_{role.upper()}", raising=False)

    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)
    session.commit = AsyncMock()

    with patch.object(auth, "get_session_factory", return_value=lambda: _FakeSessionCM(session)):
        await auth.sync_users_from_env()

    session.add.assert_not_called()


@pytest.mark.asyncio
async def test_refresh_user_cache_loads_from_db():
    users = [_make_user("user", "k1"), _make_user("jury", "k2")]
    scalars_result = MagicMock()
    scalars_result.all = MagicMock(return_value=users)
    session = MagicMock()
    session.scalars = AsyncMock(return_value=scalars_result)
    expires = datetime.now(UTC) + timedelta(days=30)
    visitors_result = MagicMock()
    visitors_result.all = MagicMock(return_value=[("v-1", expires)])
    session.execute = AsyncMock(return_value=visitors_result)

    with patch.object(auth, "get_session_factory", return_value=lambda: _FakeSessionCM(session)):
        await auth.refresh_user_cache()

    assert len(auth._cached_users) == 2
    assert {u.user_id for u in auth._cached_users} == {"user", "jury"}
    assert auth._visitor_sessions == {"v-1": expires}


def test_the_history_window_has_a_ceiling():
    """Como a `message`: sem teto, quem chama a API diretamente podia mandar
    milhares de turnos, que ficavam no estado da conversa."""
    from datetime import UTC, datetime

    import pytest as _pytest
    from pydantic import ValidationError

    from src.api.chat import ChatRequest

    turno = {"role": "user", "content": "x", "timestamp": datetime.now(UTC).isoformat()}
    ChatRequest(thread_id="t", message="q", history_window=[turno] * 20)
    with _pytest.raises(ValidationError):
        ChatRequest(thread_id="t", message="q", history_window=[turno] * 21)
    with _pytest.raises(ValidationError):
        ChatRequest(thread_id="t", message="q", history_window=[{**turno, "content": "x" * 16001}])


def test_a_message_over_1000_characters_is_refused():
    """99 % das mensagens reais têm até 165 caracteres e a maior tem 734."""
    import pytest as _pytest
    from pydantic import ValidationError

    from src.api.chat import ChatRequest

    ChatRequest(thread_id="t", message="x" * 1000)
    with _pytest.raises(ValidationError):
        ChatRequest(thread_id="t", message="x" * 1001)

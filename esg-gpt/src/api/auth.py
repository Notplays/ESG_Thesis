"""API key authentication — static keys per role (user/jury/reviewer/
experimenter), configured via .env. .env is the source of truth;
sync_users_from_env() upserts SHA-256 hashes into the `users` table on
startup.

SHA-256, not bcrypt (ADR 393). The keys are 64 random hex characters, so a
slow hash buys nothing against brute force, and it cost 0.26 s per check on
the event loop: an invalid key ran 8 checks (rate-limit key + dependency),
2 s with the whole API frozen, before any limit applied. Keys shorter than
MIN_KEY_LENGTH are refused, because an unsalted fast hash is only safe for
keys nobody can guess.

An in-memory cache (refresh_user_cache(), populated after sync at startup)
holds the small set of (user_id, role, api_key_hash) rows checked at
request time, for two reasons:
1. slowapi's key_func (rate limiting) is called synchronously, so an async
   DB lookup inside it isn't an option.
2. It avoids a Postgres round-trip on every request for something that
   only changes on a manual key rotation — which already requires a
   service restart, so a startup-refreshed cache loses nothing in practice.

Trust boundary: possession of the raw key, not a federated identity.
"""

import hashlib
import hmac
import logging
import os
from datetime import UTC, datetime

from fastapi import Cookie, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select

from src.api.db import get_session_factory
from src.models.db import User, Visitor

logger = logging.getLogger(__name__)

ROLES = ("user", "jury", "reviewer", "experimenter")

# The visitor's session on the public site (ADR 437): HttpOnly, so the page's
# JavaScript never holds it. Only `visitor` users are accepted through it — a
# role key in a cookie is refused, so the two ways in stay separate.
SESSION_COOKIE = "artemis_session"

MIN_KEY_LENGTH = 32

_bearer_scheme = HTTPBearer(auto_error=False)
_cached_users: list[User] = []
# user_id -> when the visitor's session ends; absent = not an active visitor.
_visitor_sessions: dict[str, datetime] = {}


def _hash_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode()).hexdigest()


async def sync_users_from_env() -> None:
    """Upsert users.api_key_hash from API_KEY_<ROLE> env vars.

    Idempotent — safe to call on every startup. Only re-hashes when the key
    actually changed, so a normal restart with an unchanged .env does zero
    writes.
    """
    session_factory = get_session_factory()
    async with session_factory() as session:
        for role in ROLES:
            raw_key = os.environ.get(f"API_KEY_{role.upper()}")
            if not raw_key:
                logger.warning("api_key_missing_in_env", extra={"role": role})
                continue
            if len(raw_key) < MIN_KEY_LENGTH:
                logger.error("api_key_too_short", extra={"role": role})
                continue

            key_hash = _hash_key(raw_key)
            existing = await session.scalar(select(User).where(User.user_id == role))
            if existing and hmac.compare_digest(existing.api_key_hash, key_hash):
                continue  # unchanged

            if existing:
                existing.api_key_hash = key_hash
                logger.info("api_key_rotated", extra={"user_id": role})
            else:
                session.add(User(user_id=role, role=role, api_key_hash=key_hash))
                logger.info("api_key_seeded", extra={"user_id": role})
        await session.commit()


async def refresh_user_cache() -> None:
    """Reload the in-memory user list from the DB. Call after
    sync_users_from_env() at startup — see module docstring for why this
    cache exists at all."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        users = (await session.scalars(select(User))).all()
        visitors = (
            await session.execute(
                select(Visitor.user_id, Visitor.session_expires_at).where(
                    Visitor.status == "active", Visitor.session_expires_at.is_not(None)
                )
            )
        ).all()
    _cached_users.clear()
    _cached_users.extend(users)
    _visitor_sessions.clear()
    _visitor_sessions.update({user_id: expires for user_id, expires in visitors})


def _visitor_session_valid(user: User) -> bool:
    """A visitor's token is good only while the visitor is active and inside
    the session window (security review, 2026-12-09: it used to expire only in
    the browser). Role keys are not sessions and are not affected."""
    if user.role != "visitor":
        return True
    expires = _visitor_sessions.get(user.user_id)
    return expires is not None and datetime.now(UTC) < expires


def resolve_user_sync(raw_key: str) -> User | None:
    """Verify raw_key against every cached hash. Synchronous — this is what
    slowapi's key_func calls. One hash per request, then a constant-time
    comparison against each of the handful of role keys."""
    key_hash = _hash_key(raw_key)
    for user in _cached_users:
        if hmac.compare_digest(user.api_key_hash, key_hash):
            return user
    return None


def resolve_visitor_sync(session_token: str | None) -> User | None:
    """The visitor whose session token this is, or None. Called directly (not
    through FastAPI) the cookie parameter is still its `Cookie()` default."""
    if not isinstance(session_token, str) or not session_token:
        return None
    user = resolve_user_sync(session_token)
    if user is None or user.role != "visitor" or not _visitor_session_valid(user):
        return None
    return user


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    session_token: str | None = Cookie(default=None, alias=SESSION_COOKIE),
) -> User:
    """FastAPI dependency — Authorization: Bearer <api_key>, or a visitor's
    session cookie (ADR 437)."""
    if credentials is None:
        visitor = resolve_visitor_sync(session_token)
        if visitor is not None:
            return visitor
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing API key")
    user = resolve_user_sync(credentials.credentials)
    if user is None or not _visitor_session_valid(user):
        logger.warning("api_key_invalid")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid API key")
    return user

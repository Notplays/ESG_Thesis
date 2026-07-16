"""Unit tests for src/api/rate_limit.py (Fase 1.5, IMPLEMENTATION_PLAN.md).

rate_limit_key must stay synchronous (slowapi's installed version calls
key_func(request) without await — see module docstring) — tested directly,
no ASGI app needed.
"""

import pytest
from starlette.requests import Request

from src.api import auth
from src.api.rate_limit import rate_limit_key


def _make_request(headers: dict[str, str], client_host: str = "203.0.113.5") -> Request:
    scope = {
        "type": "http",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "client": (client_host, 12345),
    }
    return Request(scope)


@pytest.fixture(autouse=True)
def _clear_cache():
    auth._cached_users.clear()
    yield
    auth._cached_users.clear()


def _seed(user_id: str, raw_key: str) -> None:
    import bcrypt

    from src.models.db import User

    auth._cached_users.append(
        User(
            user_id=user_id,
            role=user_id,
            api_key_hash=bcrypt.hashpw(raw_key.encode(), bcrypt.gensalt()).decode(),
        )
    )


def test_valid_bearer_key_resolves_to_user_id():
    _seed("jury", "jury-key")
    request = _make_request({"Authorization": "Bearer jury-key"})
    assert rate_limit_key(request) == "jury"


def test_invalid_key_falls_back_to_client_ip():
    _seed("user", "user-key")
    request = _make_request({"Authorization": "Bearer wrong-key"})
    assert rate_limit_key(request) == "203.0.113.5"


def test_missing_auth_header_falls_back_to_client_ip():
    request = _make_request({})
    assert rate_limit_key(request) == "203.0.113.5"


def test_non_bearer_scheme_falls_back_to_client_ip():
    _seed("user", "user-key")
    request = _make_request({"Authorization": "Basic dXNlcjpwYXNz"})
    assert rate_limit_key(request) == "203.0.113.5"

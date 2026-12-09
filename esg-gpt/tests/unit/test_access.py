"""Unit tests for the access-by-request pieces that need no database (ADR 437)."""

import re
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from src.api import access, auth, costs
from src.models.db import User

ALERTING = Path(__file__).resolve().parents[2] / "deploy/grafana/provisioning/alerting/esg-gpt.yml"


@pytest.fixture(autouse=True)
def _clear_cache():
    auth._cached_users.clear()
    yield
    auth._cached_users.clear()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  Ana.Silva@Example.COM ", "ana.silva@example.com"),
        ("ana@example.pt", "ana@example.pt"),
        ("not-an-email", None),
        ("a b@example.com", None),
        ("ana@localhost", None),
        ("x" * 250 + "@a.pt", None),
    ],
)
def test_normalize_email(raw, expected):
    assert access.normalize_email(raw) == expected


def test_turn_cost_uses_cached_and_output_prices():
    usage = {"prompt_tokens": 10_000, "cached_tokens": 4_000, "completion_tokens": 1_000}
    expected = (6_000 * 0.25 + 4_000 * 0.025 + 1_000 * 2.0) / 1e6
    assert costs.turn_cost_usd(usage) == pytest.approx(expected)
    assert costs.turn_cost_usd(None) == 0.0


def test_budget_and_cost_alert_use_the_same_prices():
    """The visitor budget and the daily cost alert must agree on what a turn costs."""
    sql = ALERTING.read_text(encoding="utf8")
    prices = [float(p) for p in re.findall(r"\* ([0-9.]+) / 1e6", sql)]
    assert prices == [
        costs.PRICE_INPUT_PER_M,
        costs.PRICE_CACHED_INPUT_PER_M,
        costs.PRICE_OUTPUT_PER_M,
    ]


def _user(user_id: str, role: str, raw_key: str) -> User:
    return User(user_id=user_id, role=role, api_key_hash=auth._hash_key(raw_key))


@pytest.mark.asyncio
async def test_session_cookie_authenticates_a_visitor():
    auth._cached_users.append(_user("v-1", "visitor", "visitor-session-token"))
    user = await auth.get_current_user(credentials=None, session_token="visitor-session-token")
    assert user.user_id == "v-1"


@pytest.mark.asyncio
async def test_session_cookie_never_carries_a_role_key():
    auth._cached_users.append(_user("jury", "jury", "jury-key"))
    with pytest.raises(HTTPException) as exc:
        await auth.get_current_user(credentials=None, session_token="jury-key")
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_budget_check_blocks_a_visitor_with_no_balance():
    visitor = _user("v-1", "visitor", "t")
    with (
        patch.object(access, "remaining_usd", AsyncMock(return_value=Decimal("0"))),
        pytest.raises(HTTPException) as exc,
    ):
        await access.ensure_budget(visitor)
    assert exc.value.status_code == 402
    assert exc.value.detail["code"] == "budget_exhausted"


@pytest.mark.asyncio
async def test_budget_check_lets_a_visitor_with_balance_through():
    visitor = _user("v-1", "visitor", "t")
    with patch.object(access, "remaining_usd", AsyncMock(return_value=Decimal("0.01"))):
        await access.ensure_budget(visitor)


@pytest.mark.asyncio
async def test_budget_check_ignores_role_keys():
    remaining = AsyncMock()
    with patch.object(access, "remaining_usd", remaining):
        await access.ensure_budget(_user("jury", "jury", "k"))
    remaining.assert_not_called()

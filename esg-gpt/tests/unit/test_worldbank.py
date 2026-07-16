"""Unit tests for src/tools/worldbank.py (Fase 1.6, IMPLEMENTATION_PLAN.md).

Mocks httpx/Postgres/Redis — verified live against the real World Bank API
once already (see chat/commit history); this suite locks in that behavior
without needing network access or a real stack to run.
"""

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from src.models.db import ApiCache
from src.tools import worldbank
from src.tools.worldbank import (
    WorldBankAPIError,
    fetch_indicator,
    get_cached_or_fetch,
    ingest_indicator_catalog,
)


class _FakeResponse:
    def __init__(self, json_data, status_code=200):
        self._json = json_data
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            request = httpx.Request("GET", "http://test")
            raise httpx.HTTPStatusError("error", request=request, response=MagicMock())

    def json(self):
        return self._json


def _fake_client(responses):
    """responses: a list consumed in order across successive `async with
    httpx.AsyncClient(...)` blocks (one per call site, i.e. one per retry
    attempt or per ingest_indicator_catalog loop iteration)."""
    iterator = iter(responses)

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, params=None):
            value = next(iterator)
            if isinstance(value, Exception):
                raise value
            return value

    return _Client


class _FakeSessionCM:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *args):
        pass


SUCCESS_PAYLOAD = [
    {"page": 1, "pages": 1, "per_page": 1000, "total": 2},
    [
        {
            "indicator": {"id": "SP.POP.TOTL", "value": "Population, total"},
            "country": {"id": "BR", "value": "Brazil"},
            "countryiso3code": "BRA",
            "date": "2021",
            "value": 209550294,
            "unit": "",
            "obs_status": "",
            "decimal": 0,
        },
        {
            "indicator": {"id": "SP.POP.TOTL", "value": "Population, total"},
            "country": {"id": "BR", "value": "Brazil"},
            "countryiso3code": "BRA",
            "date": "2020",
            "value": None,
            "unit": "",
            "obs_status": "",
            "decimal": 0,
        },
    ],
]

ERROR_PAYLOAD = [
    {
        "message": [
            {
                "id": "175",
                "key": "Invalid format",
                "value": "The indicator was not found. It may have been deleted or archived.",
            }
        ]
    }
]

ZERO_RESULTS_PAYLOAD = [
    {"page": 0, "pages": 0, "per_page": 0, "total": 0, "sourceid": None, "lastupdated": None},
    None,
]


@pytest.mark.asyncio
async def test_fetch_indicator_parses_success_and_computes_coverage_ratio():
    with patch("httpx.AsyncClient", _fake_client([_FakeResponse(SUCCESS_PAYLOAD)])):
        data = await fetch_indicator("SP.POP.TOTL", "BR")
    assert data["values"] == {"2021": 209550294, "2020": None}
    assert data["coverage_ratio"] == 0.5  # 1 of 2 years non-null
    assert data["first_year"] == 2020
    assert data["last_year"] == 2021


@pytest.mark.asyncio
async def test_fetch_indicator_raises_worldbank_error_on_error_shape():
    with (
        patch("httpx.AsyncClient", _fake_client([_FakeResponse(ERROR_PAYLOAD)])),
        pytest.raises(WorldBankAPIError, match="archived"),
    ):
        await fetch_indicator("EN.ATM.CO2E.PC", "BR")


@pytest.mark.asyncio
async def test_fetch_indicator_handles_none_data_as_zero_coverage():
    with patch("httpx.AsyncClient", _fake_client([_FakeResponse(ZERO_RESULTS_PAYLOAD)])):
        data = await fetch_indicator("SP.POP.TOTL", "BR", date_range="1300:1310")
    assert data["values"] == {}
    assert data["coverage_ratio"] == 0.0
    assert data["first_year"] is None
    assert data["last_year"] is None


@pytest.mark.asyncio
async def test_fetch_indicator_retries_on_timeout_then_succeeds():
    responses = [httpx.TimeoutException("timeout"), _FakeResponse(SUCCESS_PAYLOAD)]
    with patch("httpx.AsyncClient", _fake_client(responses)):
        data = await fetch_indicator("SP.POP.TOTL", "BR")
    assert data["coverage_ratio"] == 0.5


@pytest.mark.asyncio
async def test_fetch_indicator_raises_timeout_error_after_exhausting_retries():
    responses = [httpx.TimeoutException("timeout")] * worldbank.RETRY_ATTEMPTS
    with patch("httpx.AsyncClient", _fake_client(responses)), pytest.raises(TimeoutError):
        await fetch_indicator("SP.POP.TOTL", "BR")


@pytest.mark.asyncio
async def test_get_cached_or_fetch_returns_cached_result_without_hitting_api():
    cached_payload = {
        "indicator_code": "SP.POP.TOTL",
        "country_code": "BR",
        "values": {"2021": 209550294},
        "coverage_ratio": 1.0,
        "first_year": 2021,
        "last_year": 2021,
        "cache_hit": False,
        "data_snapshot_id": "existing-snapshot-id",
    }
    redis_mock = MagicMock()
    redis_mock.get = AsyncMock(return_value=json.dumps(cached_payload))

    with patch.object(worldbank, "get_redis", return_value=redis_mock):
        result = await get_cached_or_fetch("SP.POP.TOTL", "BR")

    assert result["cache_hit"] is True
    assert result["data_snapshot_id"] == "existing-snapshot-id"
    redis_mock.get.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_cached_or_fetch_writes_snapshot_and_cache_on_full_miss():
    """Redis miss AND Postgres miss -> real fetch, INSERT (not UPDATE) into
    both data_snapshots and api_cache."""
    redis_mock = MagicMock()
    redis_mock.get = AsyncMock(return_value=None)
    redis_mock.set = AsyncMock()

    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)  # no existing api_cache row
    session.commit = AsyncMock()

    with (
        patch.object(worldbank, "get_redis", return_value=redis_mock),
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch("httpx.AsyncClient", _fake_client([_FakeResponse(SUCCESS_PAYLOAD)])),
    ):
        result = await get_cached_or_fetch("SP.POP.TOTL", "BR")

    assert result["cache_hit"] is False
    assert "data_snapshot_id" in result
    assert session.add.call_count == 2  # DataSnapshot + ApiCache (new row)
    session.commit.assert_awaited_once()
    redis_mock.set.assert_awaited_once_with(
        worldbank._cache_key("SP.POP.TOTL", "BR", None),
        redis_mock.set.call_args[0][1],
        ex=worldbank.REDIS_CACHE_TTL_SECONDS,
    )


@pytest.mark.asyncio
async def test_get_cached_or_fetch_serves_from_postgres_on_redis_miss():
    """Redis miss but a still-valid api_cache row exists -> served from
    Postgres, never calls the real API, and Postgres itself is NOT
    mutated (no session.add, no session.commit) — reading must not extend
    the row's own expiry."""
    now = datetime.now(UTC)
    existing_row = ApiCache(
        cache_key=worldbank._cache_key("SP.POP.TOTL", "BR", None),
        indicator_code="SP.POP.TOTL",
        country_code="BR",
        response={
            "indicator_code": "SP.POP.TOTL",
            "country_code": "BR",
            "values": {"2021": 209550294},
            "coverage_ratio": 1.0,
            "first_year": 2021,
            "last_year": 2021,
            "cache_hit": False,
            "data_snapshot_id": "pg-snapshot-id",
        },
        expires_at=now + timedelta(days=3),  # well within the 7d postgres TTL
    )
    redis_mock = MagicMock()
    redis_mock.get = AsyncMock(return_value=None)
    redis_mock.set = AsyncMock()

    session = MagicMock()
    session.scalar = AsyncMock(return_value=existing_row)
    session.commit = AsyncMock()

    with (
        patch.object(worldbank, "get_redis", return_value=redis_mock),
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch("httpx.AsyncClient", _fake_client([])),  # would raise StopIteration if ever called
    ):
        result = await get_cached_or_fetch("SP.POP.TOTL", "BR")

    assert result["cache_hit"] is True
    assert result["data_snapshot_id"] == "pg-snapshot-id"
    session.add.assert_not_called()
    session.commit.assert_not_called()
    # ~3 days left in Postgres, but Redis's own policy caps it at 24h.
    redis_mock.set.assert_awaited_once()
    assert redis_mock.set.call_args.kwargs["ex"] == worldbank.REDIS_CACHE_TTL_SECONDS


@pytest.mark.asyncio
async def test_get_cached_or_fetch_updates_expired_postgres_row_not_inserts():
    """An expired api_cache row for this cache_key must be UPDATEd, not
    INSERTed again (cache_key is the primary key)."""
    now = datetime.now(UTC)
    expired_row = ApiCache(
        cache_key=worldbank._cache_key("SP.POP.TOTL", "BR", None),
        indicator_code="SP.POP.TOTL",
        country_code="BR",
        response={"stale": True},
        expires_at=now - timedelta(days=1),  # already expired
    )
    redis_mock = MagicMock()
    redis_mock.get = AsyncMock(return_value=None)
    redis_mock.set = AsyncMock()

    session = MagicMock()
    session.scalar = AsyncMock(return_value=expired_row)
    session.commit = AsyncMock()

    with (
        patch.object(worldbank, "get_redis", return_value=redis_mock),
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch("httpx.AsyncClient", _fake_client([_FakeResponse(SUCCESS_PAYLOAD)])),
    ):
        result = await get_cached_or_fetch("SP.POP.TOTL", "BR")

    assert result["cache_hit"] is False
    session.add.assert_called_once()  # only DataSnapshot — ApiCache row reused, not re-added
    assert expired_row.response["indicator_code"] == "SP.POP.TOTL"  # overwritten in place
    assert expired_row.expires_at > now
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_ingest_indicator_catalog_inserts_new_indicator():
    catalog_payload = [
        {"page": 1, "pages": 1, "per_page": "50", "total": 1},
        [
            {
                "id": "SP.POP.TOTL",
                "name": "Population, total",
                "unit": "",
                "source": {"id": "2", "value": "World Development Indicators"},
                "sourceNote": "Total population...",
                "sourceOrganization": "UN",
                "topics": [{"id": "19", "value": "Climate Change"}],
            }
        ],
    ]
    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)
    session.commit = AsyncMock()

    with (
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch("httpx.AsyncClient", _fake_client([_FakeResponse(catalog_payload)])),
    ):
        await ingest_indicator_catalog(["SP.POP.TOTL"])

    session.add.assert_called_once()
    added = session.add.call_args[0][0]
    assert added.indicator_code == "SP.POP.TOTL"
    assert added.name == "Population, total"
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_ingest_indicator_catalog_skips_indicator_not_found():
    session = MagicMock()
    session.commit = AsyncMock()

    with (
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch("httpx.AsyncClient", _fake_client([_FakeResponse(ERROR_PAYLOAD)])),
    ):
        await ingest_indicator_catalog(["EN.ATM.CO2E.PC"])

    session.add.assert_not_called()

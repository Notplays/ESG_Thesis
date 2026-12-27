"""Unit tests for src/tools/worldbank.py (Fase 1.6).

Mocks httpx/Postgres/Redis — verified live against the real World Bank API
once already (see chat/commit history); this suite locks in that behavior
without needing network access or a real stack to run.
"""

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, call, patch

import httpx
import pytest
from sqlalchemy.dialects import postgresql

from src.models.db import ApiCache, IndicatorCatalog
from src.tools import worldbank
from src.tools.worldbank import (
    WorldBankAPIError,
    _pick_common_year,
    fetch_indicator,
    fetch_indicator_metadata,
    fetch_indicator_multi,
    get_cached_or_fetch,
    get_cached_or_fetch_bulk,
    get_cached_or_fetch_many,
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


class _NonJsonResponse:
    """Live-confirmed: the rich metadata endpoint returns XML with status
    200 (not the rest of the API's 1-element JSON error format) when
    (source_id, indicator_code) is invalid — .json() raises
    JSONDecodeError, simulated here."""

    status_code = 200

    def raise_for_status(self):
        pass

    def json(self):
        raise json.JSONDecodeError("Expecting value", "", 0)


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

RICH_METADATA_PAYLOAD = {
    "page": 1,
    "pages": 1,
    "per_page": "5000",
    "total": 1,
    "source": [
        {
            "id": "2",
            "name": "World Development Indicators",
            "concept": [
                {
                    "id": "Series",
                    "variable": [
                        {
                            "id": "SP.POP.TOTL",
                            "metatype": [
                                {"id": "Longdefinition", "value": "Total population is..."},
                                {"id": "Periodicity", "value": "Annual"},
                                {"id": "Aggregationmethod", "value": "Sum"},
                                {
                                    "id": "Statisticalconceptandmethodology",
                                    "value": "Formal methodology text.",
                                },
                                {"id": "Othernotes", "value": "Supplementary notes text."},
                                # Developmentrelevance/Limitationsandexceptions
                                # deliberately absent — not every indicator has
                                # every field (live-confirmed). Statistical
                                # concept and methodology + Other notes are
                                # BOTH present, with DIFFERENT content, on
                                # purpose — same real case as SI.POV.GINI,
                                # confirms they aren't merged into one field.
                            ],
                        }
                    ],
                }
            ],
        }
    ],
}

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
    # first_year/last_year mean "year WITH a value" — 2020 is null, so it
    # must never surface here even though the API returned an entry for
    # it (bug fixed: this used to assert first_year == 2020).
    assert data["first_year"] == 2021
    assert data["last_year"] == 2021


@pytest.mark.asyncio
async def test_fetch_indicator_first_last_year_skip_null_boundary_years():
    """Distinguishes "first/last year returned by the API" from "first/
    last year with a real value" more clearly than the fixture above
    (which only has one non-null year, so first_year==last_year there
    either way) — 2018 and 2021 are both null, so a correct fix must
    report 2019/2020, not 2018/2021."""
    payload = [
        {"page": 1, "pages": 1, "per_page": "1000", "total": 4},
        [
            {
                "indicator": {"id": "SP.POP.TOTL", "value": "Population, total"},
                "country": {"id": "BR", "value": "Brazil"},
                "countryiso3code": "BRA",
                "date": "2021",
                "value": None,
                "unit": "",
                "obs_status": "",
                "decimal": 0,
            },
            {
                "indicator": {"id": "SP.POP.TOTL", "value": "Population, total"},
                "country": {"id": "BR", "value": "Brazil"},
                "countryiso3code": "BRA",
                "date": "2020",
                "value": 213000000,
                "unit": "",
                "obs_status": "",
                "decimal": 0,
            },
            {
                "indicator": {"id": "SP.POP.TOTL", "value": "Population, total"},
                "country": {"id": "BR", "value": "Brazil"},
                "countryiso3code": "BRA",
                "date": "2019",
                "value": 211000000,
                "unit": "",
                "obs_status": "",
                "decimal": 0,
            },
            {
                "indicator": {"id": "SP.POP.TOTL", "value": "Population, total"},
                "country": {"id": "BR", "value": "Brazil"},
                "countryiso3code": "BRA",
                "date": "2018",
                "value": None,
                "unit": "",
                "obs_status": "",
                "decimal": 0,
            },
        ],
    ]
    with patch("httpx.AsyncClient", _fake_client([_FakeResponse(payload)])):
        data = await fetch_indicator("SP.POP.TOTL", "BR")
    assert data["first_year"] == 2019
    assert data["last_year"] == 2020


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
    with (
        patch("httpx.AsyncClient", _fake_client(responses)),
        patch.object(worldbank.asyncio, "sleep", AsyncMock()),
    ):
        data = await fetch_indicator("SP.POP.TOTL", "BR")
    assert data["coverage_ratio"] == 0.5


@pytest.mark.asyncio
async def test_fetch_indicator_raises_timeout_error_after_exhausting_retries():
    responses = [httpx.TimeoutException("timeout")] * worldbank.RETRY_ATTEMPTS
    with (
        patch("httpx.AsyncClient", _fake_client(responses)),
        patch.object(worldbank.asyncio, "sleep", AsyncMock()),
        pytest.raises(TimeoutError),
    ):
        await fetch_indicator("SP.POP.TOTL", "BR")


@pytest.mark.asyncio
async def test_fetch_indicator_backs_off_exponentially_between_retries():
    """Regression: retrying immediately after a transient failure (rate
    limit, momentary overload) tends to hit the same wall again — a
    growing delay between attempts gives the API a chance to recover."""
    responses = [httpx.TimeoutException("timeout")] * worldbank.RETRY_ATTEMPTS
    with (
        patch("httpx.AsyncClient", _fake_client(responses)),
        patch.object(worldbank.asyncio, "sleep", AsyncMock()) as mock_sleep,
        pytest.raises(TimeoutError),
    ):
        await fetch_indicator("SP.POP.TOTL", "BR")

    # RETRY_ATTEMPTS failures -> sleeps between attempts, never after the last.
    # DERIVADO e não escrito à mão: o número de tentativas mudou (ADR 354) e um
    # literal aqui quebrava o teste por uma razão que não é a que ele mede.
    esperados = [call(2**i) for i in range(worldbank.RETRY_ATTEMPTS - 1)]
    assert mock_sleep.await_args_list == esperados


def _upsert(session) -> dict:
    """The column values of the last cache upsert the code executed."""
    stmt = session.execute.await_args[0][0]
    return stmt.compile(dialect=postgresql.dialect()).params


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
    session.execute = AsyncMock()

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
    session.add.assert_called_once()  # DataSnapshot; the ApiCache row is an upsert
    assert _upsert(session)["response"]["data_snapshot_id"] == result["data_snapshot_id"]
    session.commit.assert_awaited_once()
    redis_mock.set.assert_awaited_once_with(
        worldbank._cache_key("SP.POP.TOTL", "BR", None),
        redis_mock.set.call_args[0][1],
        ex=worldbank.REDIS_CACHE_TTL_SECONDS,
    )


@pytest.mark.asyncio
async def test_get_cached_or_fetch_bulk_returns_cached_snapshot_id_without_hitting_api():
    cached_payload = {
        "values": {"PRT": 4.2, "BRA": 5.1},
        "year": 2021,
        "coverage_ratio": 1.0,
        "data_snapshot_id": "existing-bulk-snapshot",
    }
    redis_mock = MagicMock()
    redis_mock.get = AsyncMock(return_value=json.dumps(cached_payload))

    with patch.object(worldbank, "get_redis", return_value=redis_mock):
        values, year, coverage_ratio, cache_hit, data_snapshot_id = await get_cached_or_fetch_bulk(
            "SP.POP.TOTL", ["PRT", "BRA"], requested_year=2021
        )

    assert cache_hit is True
    assert data_snapshot_id == "existing-bulk-snapshot"
    redis_mock.get.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_cached_or_fetch_bulk_writes_one_snapshot_row_not_one_per_country():
    """The whole point of the bulk path: ONE BulkDataSnapshot write per
    call, covering every requested country — never a write per country,
    which would reintroduce the cost the bulk path exists to avoid. The
    second write (BulkApiCache) is the new Postgres read tier, one row
    per cache_key, not per country either."""
    redis_mock = MagicMock()
    redis_mock.get = AsyncMock(return_value=None)
    redis_mock.set = AsyncMock()

    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)
    session.commit = AsyncMock()
    session.execute = AsyncMock()

    fake_by_year = {2021: {"PRT": 4.2, "BRA": 5.1, "DEU": 3.0}}

    with (
        patch.object(worldbank, "get_redis", return_value=redis_mock),
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch.object(worldbank, "fetch_indicator_bulk", AsyncMock(return_value=fake_by_year)),
    ):
        values, year, coverage_ratio, cache_hit, data_snapshot_id = await get_cached_or_fetch_bulk(
            "SP.POP.TOTL", ["PRT", "BRA", "DEU"], requested_year=2021
        )

    assert cache_hit is False
    assert data_snapshot_id is not None
    session.add.assert_called_once()  # BulkDataSnapshot; the BulkApiCache row is an upsert
    snapshot = session.add.call_args[0][0]
    assert snapshot.values == {"PRT": 4.2, "BRA": 5.1, "DEU": 3.0}
    assert snapshot.year == 2021
    cache_row = _upsert(session)
    assert cache_row["country_selector"] == "BRA;DEU;PRT"
    assert cache_row["response"]["data_snapshot_id"] == data_snapshot_id
    redis_mock.set.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_cached_or_fetch_bulk_skips_snapshot_when_there_is_no_year():
    """year is None only when there's genuinely no data for this indicator
    in any year — nothing to make reproducible, so no snapshot is written
    and data_snapshot_id stays None (same semantics as coverage_ratio==0.0
    elsewhere in this module)."""
    redis_mock = MagicMock()
    redis_mock.get = AsyncMock(return_value=None)
    redis_mock.set = AsyncMock()

    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)
    session.commit = AsyncMock()

    with (
        patch.object(worldbank, "get_redis", return_value=redis_mock),
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch.object(worldbank, "fetch_indicator_bulk", AsyncMock(return_value={})),
    ):
        values, year, coverage_ratio, cache_hit, data_snapshot_id = await get_cached_or_fetch_bulk(
            "SP.POP.TOTL", ["PRT"]
        )

    assert year is None
    assert data_snapshot_id is None
    session.add.assert_not_called()  # neither BulkDataSnapshot nor BulkApiCache


@pytest.mark.asyncio
async def test_get_cached_or_fetch_bulk_serves_from_postgres_on_redis_miss():
    """Redis miss but a still-valid bulk_api_cache row exists -> served
    from Postgres, never calls the real API, and Postgres itself is NOT
    mutated (no session.add, no session.commit) — mirrors
    test_get_cached_or_fetch_serves_from_postgres_on_redis_miss for the
    per-country path, resolving what used to be an asymmetry: the bulk
    path only had Redis, no Postgres read tier."""
    now = datetime.now(UTC)
    existing_row = worldbank.BulkApiCache(
        cache_key="worldbank:bulk:BRA;PRT:SP.POP.TOTL:2021",
        indicator_code="SP.POP.TOTL",
        country_selector="BRA;PRT",
        response={
            "values": {"PRT": 4.2, "BRA": 5.1},
            "year": 2021,
            "coverage_ratio": 1.0,
            "data_snapshot_id": "pg-bulk-snapshot-id",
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
        patch.object(worldbank, "fetch_indicator_bulk", AsyncMock(side_effect=AssertionError)),
    ):
        values, year, coverage_ratio, cache_hit, data_snapshot_id = await get_cached_or_fetch_bulk(
            "SP.POP.TOTL", ["PRT", "BRA"], requested_year=2021
        )

    assert cache_hit is True
    assert data_snapshot_id == "pg-bulk-snapshot-id"
    assert year == 2021
    session.add.assert_not_called()
    session.commit.assert_not_called()
    # ~3 days left in Postgres, but Redis's own policy caps it at 24h.
    redis_mock.set.assert_awaited_once()
    assert redis_mock.set.call_args.kwargs["ex"] == worldbank.REDIS_CACHE_TTL_SECONDS


def test_pick_common_year_uses_most_recent_year_even_if_an_older_year_covers_more():
    """No requested_year -> the single latest year, never a search for
    whichever year in the window happens to have the best coverage."""
    by_year = {
        2019: {"PRT": 4.2, "BRA": 5.1, "DEU": 3.0},  # full coverage, but older
        2021: {"PRT": 4.5, "BRA": None, "DEU": None},  # latest, partial coverage
    }

    year, values, coverage_ratio = _pick_common_year(by_year, ["PRT", "BRA", "DEU"])

    assert year == 2021
    assert values == {"PRT": 4.5, "BRA": None, "DEU": None}
    assert coverage_ratio == pytest.approx(1 / 3)


def test_pick_common_year_requested_year_always_wins_even_with_worse_coverage():
    by_year = {
        2019: {"PRT": 4.2, "BRA": 5.1, "DEU": 3.0},
        2021: {"PRT": 4.5, "BRA": None, "DEU": None},
    }

    year, values, coverage_ratio = _pick_common_year(
        by_year, ["PRT", "BRA", "DEU"], requested_year=2019
    )

    assert year == 2019
    assert coverage_ratio == 1.0


def test_pick_common_year_requested_year_absent_from_by_year_reports_zero_coverage():
    """A requested year with no data must stay distinguishable from 'no year
    requested' — never silently substitute a different year."""
    by_year = {2021: {"PRT": 4.5}}

    year, values, coverage_ratio = _pick_common_year(by_year, ["PRT"], requested_year=2030)

    assert year == 2030
    assert values == {}
    assert coverage_ratio == 0.0


def test_pick_common_year_empty_by_year_returns_none():
    year, values, coverage_ratio = _pick_common_year({}, ["PRT"], requested_year=None)

    assert year is None
    assert values == {}
    assert coverage_ratio == 0.0


def test_cache_key_with_mrnev_differs_from_plain_key():
    """Regression: a "latest value only" response and a full-history
    response for the same (country, indicator, date_range) must never
    share a cache slot — whichever is written first would silently
    shadow the other on every later read."""
    plain = worldbank._cache_key("SP.POP.TOTL", "BR", None)
    with_mrnev = worldbank._cache_key("SP.POP.TOTL", "BR", None, mrnev=1)
    assert plain != with_mrnev


@pytest.mark.asyncio
async def test_fetch_indicator_passes_mrnev_to_the_api():
    captured_params = {}

    class _RecordingClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, params=None):
            captured_params.update(params or {})
            return _FakeResponse(SUCCESS_PAYLOAD)

    with patch("httpx.AsyncClient", _RecordingClient):
        await fetch_indicator("SP.POP.TOTL", "BR", mrnev=1)

    assert captured_params["mrnev"] == "1"


@pytest.mark.asyncio
async def test_get_cached_or_fetch_uses_distinct_cache_key_when_mrnev_set():
    """Same regression as the _cache_key unit test above, but end-to-end:
    a mrnev=1 call must write under a different Redis key than a plain
    call for the same indicator+country would."""
    redis_mock = MagicMock()
    redis_mock.get = AsyncMock(return_value=None)
    redis_mock.set = AsyncMock()

    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)
    session.commit = AsyncMock()
    session.execute = AsyncMock()

    with (
        patch.object(worldbank, "get_redis", return_value=redis_mock),
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch("httpx.AsyncClient", _fake_client([_FakeResponse(SUCCESS_PAYLOAD)])),
    ):
        await get_cached_or_fetch("SP.POP.TOTL", "BR", mrnev=1)

    used_key = redis_mock.set.call_args[0][0]
    assert used_key == worldbank._cache_key("SP.POP.TOTL", "BR", None, mrnev=1)
    assert used_key != worldbank._cache_key("SP.POP.TOTL", "BR", None)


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
async def test_get_cached_or_fetch_overwrites_an_expired_row_with_an_upsert():
    """An expired api_cache row is overwritten through INSERT ... ON CONFLICT
    DO UPDATE: a plain INSERT over it, or over a row a concurrent request just
    wrote, failed with IntegrityError (cache_key is the primary key, ADR 393)."""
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
    session.execute = AsyncMock()

    with (
        patch.object(worldbank, "get_redis", return_value=redis_mock),
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch("httpx.AsyncClient", _fake_client([_FakeResponse(SUCCESS_PAYLOAD)])),
    ):
        result = await get_cached_or_fetch("SP.POP.TOTL", "BR")

    assert result["cache_hit"] is False
    session.add.assert_called_once()  # only DataSnapshot
    stmt = session.execute.await_args[0][0]
    assert "ON CONFLICT (cache_key) DO UPDATE" in str(stmt.compile(dialect=postgresql.dialect()))
    assert _upsert(session)["expires_at"] > now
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
    session.scalars = AsyncMock(return_value=[])
    session.commit = AsyncMock()

    with (
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch(
            "httpx.AsyncClient",
            _fake_client([_FakeResponse(catalog_payload), _FakeResponse(RICH_METADATA_PAYLOAD)]),
        ),
    ):
        await ingest_indicator_catalog(["SP.POP.TOTL"])

    session.add.assert_called_once()
    added = session.add.call_args[0][0]
    assert added.indicator_code == "SP.POP.TOTL"
    assert added.name == "Population, total"
    assert added.long_definition == "Total population is..."
    assert added.periodicity == "Annual"
    assert added.aggregation_method == "Sum"
    assert added.statistical_methodology == "Formal methodology text."
    assert added.other_notes == "Supplementary notes text."  # campo à parte, não fundido
    assert added.development_relevance is None  # ausente do metatype, não erro
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_ingest_indicator_catalog_skips_indicator_not_found():
    session = MagicMock()
    session.commit = AsyncMock()
    session.scalar = AsyncMock(return_value=None)  # never had a row to begin with
    session.scalars = AsyncMock(return_value=[])
    session.delete = AsyncMock()

    with (
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch("httpx.AsyncClient", _fake_client([_FakeResponse(ERROR_PAYLOAD)])),
    ):
        await ingest_indicator_catalog(["EN.ATM.CO2E.PC"])

    session.add.assert_not_called()  # nunca chega a tentar a rich metadata
    session.delete.assert_not_called()


@pytest.mark.asyncio
async def test_ingest_indicator_catalog_deletes_archived_indicator_with_existing_row():
    """Regression: an indicator that's already in the catalog but the API
    now reports archived used to be silently left in place — still
    resolvable by the agent even though its data endpoint is gone
    (the ADR 23 ghost-point failure mode, one layer down in Postgres)."""
    existing_row = IndicatorCatalog(indicator_code="EN.ATM.CO2E.PC", name="stale name")
    session = MagicMock()
    session.commit = AsyncMock()
    session.scalar = AsyncMock(return_value=existing_row)
    session.scalars = AsyncMock(return_value=[])
    session.delete = AsyncMock()

    with (
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch("httpx.AsyncClient", _fake_client([_FakeResponse(ERROR_PAYLOAD)])),
    ):
        await ingest_indicator_catalog(["EN.ATM.CO2E.PC"])

    session.delete.assert_awaited_once_with(existing_row)
    session.add.assert_not_called()


@pytest.mark.asyncio
async def test_ingest_indicator_catalog_deletes_rows_dropped_from_the_list():
    """Regression: a row whose code silently fell out of indicator_codes
    (curation change, not an API archival) used to sit forever, never
    re-checked, never removed — resolvable in Postgres and, via the
    downstream Qdrant sync, in semantic search too (ADR 55)."""
    orphaned_row = IndicatorCatalog(indicator_code="EN.GHG.CH4.AG.MT.CE.AR5", name="orphaned")
    session = MagicMock()
    session.commit = AsyncMock()
    session.scalars = AsyncMock(return_value=[orphaned_row])
    session.delete = AsyncMock()

    with (
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch("httpx.AsyncClient", _fake_client([])),  # indicator_codes is empty, no HTTP calls
    ):
        await ingest_indicator_catalog([])

    session.delete.assert_awaited_once_with(orphaned_row)
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_ingest_indicator_catalog_skips_code_on_network_failure_without_crashing():
    """Regression: an API outage (timeout/connection error/5xx) for one
    code used to raise unhandled, aborting the whole batch — and, worse,
    could be misread as "archived" if it happened to reach the not-found
    check. Now it's caught before that check, logged, and skipped; the
    row (if any) is left untouched, and the batch still reaches commit."""
    session = MagicMock()
    session.commit = AsyncMock()
    session.scalar = AsyncMock()
    session.scalars = AsyncMock(return_value=[])
    session.delete = AsyncMock()

    request = httpx.Request("GET", "http://test")
    with (
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch("httpx.AsyncClient", _fake_client([httpx.ConnectError("boom", request=request)])),
    ):
        await ingest_indicator_catalog(["SP.POP.TOTL"])

    session.scalar.assert_not_called()  # never even checked archival/existing-row state
    session.add.assert_not_called()
    session.delete.assert_not_called()
    session.commit.assert_awaited_once()  # batch still completes


@pytest.mark.asyncio
async def test_ingest_indicator_catalog_handles_rich_metadata_network_failure_gracefully():
    """Same resilience as the JSONDecodeError case, but for a network
    failure on the rich metadata endpoint specifically — the main upsert
    must still go through with the 6 rich fields left None."""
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
    session.scalars = AsyncMock(return_value=[])
    session.commit = AsyncMock()

    request = httpx.Request("GET", "http://test")
    with (
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch(
            "httpx.AsyncClient",
            _fake_client(
                [_FakeResponse(catalog_payload), httpx.ConnectError("boom", request=request)]
            ),
        ),
    ):
        await ingest_indicator_catalog(["SP.POP.TOTL"])

    added = session.add.call_args[0][0]
    assert added.name == "Population, total"  # upsert principal não afetado
    assert added.long_definition is None


@pytest.mark.asyncio
async def test_ingest_indicator_catalog_handles_missing_rich_metadata_gracefully():
    """(source_id, code) sem rich metadata (XML/JSONDecodeError, achado
    ao vivo) não deve travar a ingestão — só os 6 campos novos ficam
    None, o resto do upsert continua normal."""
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
    session.scalars = AsyncMock(return_value=[])
    session.commit = AsyncMock()

    with (
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch(
            "httpx.AsyncClient",
            _fake_client([_FakeResponse(catalog_payload), _NonJsonResponse()]),
        ),
    ):
        await ingest_indicator_catalog(["SP.POP.TOTL"])

    added = session.add.call_args[0][0]
    assert added.name == "Population, total"  # upsert principal não afetado
    assert added.long_definition is None
    assert added.periodicity is None


@pytest.mark.asyncio
async def test_ingest_indicator_catalog_preserves_rich_fields_on_transient_metadata_failure():
    """Regression: a rich-metadata call failing this cycle (network blip,
    malformed response) used to wipe out already-known rich fields with
    None on the next sync, even though nothing about the indicator
    actually changed. Must leave them untouched instead."""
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
    old_sync_time = datetime(2020, 1, 1, tzinfo=UTC)
    existing_row = IndicatorCatalog(
        indicator_code="SP.POP.TOTL",
        name="Population, total (stale)",
        statistical_methodology="Already-known methodology text.",
        last_synced_at=old_sync_time,
    )
    session = MagicMock()
    session.scalar = AsyncMock(return_value=existing_row)
    session.scalars = AsyncMock(return_value=[])
    session.commit = AsyncMock()

    request = httpx.Request("GET", "http://test")
    with (
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch(
            "httpx.AsyncClient",
            _fake_client(
                [_FakeResponse(catalog_payload), httpx.ConnectError("boom", request=request)]
            ),
        ),
    ):
        await ingest_indicator_catalog(["SP.POP.TOTL"])

    assert existing_row.name == "Population, total"  # core fields still refresh
    assert existing_row.statistical_methodology == "Already-known methodology text."  # preserved
    assert existing_row.last_synced_at == old_sync_time  # not advanced — rich call failed


@pytest.mark.asyncio
async def test_ingest_indicator_catalog_advances_last_synced_at_when_both_calls_succeed():
    """Counterpart to the transient-failure test above: last_synced_at
    only means something if it actually advances on the healthy path."""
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
    old_sync_time = datetime(2020, 1, 1, tzinfo=UTC)
    existing_row = IndicatorCatalog(
        indicator_code="SP.POP.TOTL", name="Population, total (stale)", last_synced_at=old_sync_time
    )
    session = MagicMock()
    session.scalar = AsyncMock(return_value=existing_row)
    session.scalars = AsyncMock(return_value=[])
    session.commit = AsyncMock()

    with (
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch(
            "httpx.AsyncClient",
            _fake_client([_FakeResponse(catalog_payload), _FakeResponse(RICH_METADATA_PAYLOAD)]),
        ),
    ):
        await ingest_indicator_catalog(["SP.POP.TOTL"])

    assert existing_row.last_synced_at > old_sync_time


@pytest.mark.asyncio
async def test_fetch_indicator_metadata_parses_metatype_fields():
    with patch("httpx.AsyncClient", _fake_client([_FakeResponse(RICH_METADATA_PAYLOAD)])):
        result = await fetch_indicator_metadata("SP.POP.TOTL", "2")

    assert result == {
        "Longdefinition": "Total population is...",
        "Periodicity": "Annual",
        "Aggregationmethod": "Sum",
        "Statisticalconceptandmethodology": "Formal methodology text.",
        "Othernotes": "Supplementary notes text.",
    }


@pytest.mark.asyncio
async def test_fetch_indicator_metadata_returns_none_on_non_json_response():
    """None (not {}) signals "couldn't tell" — the caller must not treat
    this as a confirmed empty answer and overwrite existing rich fields."""
    with patch("httpx.AsyncClient", _fake_client([_NonJsonResponse()])):
        result = await fetch_indicator_metadata("NOT.A.REAL.CODE", "57")

    assert result is None


# --- fetch_indicator_multi / get_cached_or_fetch_many ---------------------

MULTI_COUNTRY_PAYLOAD = [
    {"page": 1, "pages": 1, "per_page": 1000, "total": 4},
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
            "country": {"id": "PT", "value": "Portugal"},
            "countryiso3code": "PRT",
            "date": "2021",
            "value": 10361831,
            "unit": "",
            "obs_status": "",
            "decimal": 0,
        },
    ],
]


@pytest.mark.asyncio
async def test_fetch_indicator_multi_makes_one_call_and_splits_by_country():
    with patch("httpx.AsyncClient", _fake_client([_FakeResponse(MULTI_COUNTRY_PAYLOAD)])):
        result = await fetch_indicator_multi("SP.POP.TOTL", ["PRT", "BRA"])

    assert set(result.keys()) == {"PRT", "BRA"}
    assert result["PRT"]["values"] == {"2021": 10361831}
    assert result["BRA"]["values"] == {"2021": 209550294}
    assert result["PRT"]["coverage_ratio"] == 1.0


@pytest.mark.asyncio
async def test_an_income_group_with_an_empty_iso3_is_kept():
    """The World Bank returns HIC with countryiso3code "" and id "XD" (ADR 454)."""
    grupo = {
        **MULTI_COUNTRY_PAYLOAD[1][1],
        "country": {"id": "XD", "value": "High income"},
        "countryiso3code": "",
        "value": 12.97,
    }
    payload = [MULTI_COUNTRY_PAYLOAD[0], [MULTI_COUNTRY_PAYLOAD[1][0], grupo]]
    with patch("httpx.AsyncClient", _fake_client([_FakeResponse(payload)])):
        result = await fetch_indicator_multi("SP.POP.TOTL", ["HIC", "BRA"])

    assert result["HIC"]["values"] == {"2021": 12.97}


@pytest.mark.asyncio
async def test_fetch_indicator_multi_country_with_no_entries_gets_empty_result():
    """A requested country absent from the combined response (e.g. no data
    at all in range) still gets an entry — empty values, coverage_ratio
    0.0 — same as a solo fetch_indicator call would give it, never just
    missing from the returned dict."""
    payload = [
        {"page": 1, "pages": 1, "per_page": 1000, "total": 1},
        [MULTI_COUNTRY_PAYLOAD[1][0]],  # only BRA in the response
    ]
    with patch("httpx.AsyncClient", _fake_client([_FakeResponse(payload)])):
        result = await fetch_indicator_multi("SP.POP.TOTL", ["PRT", "BRA"])

    assert result["PRT"]["values"] == {}
    assert result["PRT"]["coverage_ratio"] == 0.0
    assert result["PRT"]["first_year"] is None


@pytest.mark.asyncio
async def test_get_cached_or_fetch_many_all_redis_hits_never_touches_postgres_or_api():
    redis_mock = MagicMock()
    redis_mock.get = AsyncMock(
        side_effect=[
            json.dumps({"values": {"2021": 4.2}, "cache_hit": True, "data_snapshot_id": "s-prt"}),
            json.dumps({"values": {"2021": 5.1}, "cache_hit": True, "data_snapshot_id": "s-bra"}),
        ]
    )

    with (
        patch.object(worldbank, "get_redis", return_value=redis_mock),
        patch.object(worldbank, "fetch_indicator_multi", AsyncMock(side_effect=AssertionError)),
    ):
        results = await get_cached_or_fetch_many("SP.POP.TOTL", ["PRT", "BRA"])

    assert [r["data_snapshot_id"] for r in results] == ["s-prt", "s-bra"]


@pytest.mark.asyncio
async def test_get_cached_or_fetch_many_combines_only_the_missing_countries():
    """PRT is a Redis hit, BRA and DEU are full misses — only BRA/DEU
    should reach fetch_indicator_multi, combined into ONE call, never a
    call per missing country."""
    redis_mock = MagicMock()
    redis_mock.get = AsyncMock(
        side_effect=[
            json.dumps(
                {
                    "country_code": "PRT",
                    "values": {"2021": 4.2},
                    "cache_hit": True,
                    "data_snapshot_id": "s-prt",
                }
            ),
            None,
            None,
        ]
    )
    redis_mock.set = AsyncMock()

    session = MagicMock()
    session.scalars = AsyncMock(return_value=MagicMock(all=MagicMock(return_value=[])))
    session.commit = AsyncMock()
    session.execute = AsyncMock()

    multi_mock = AsyncMock(
        return_value={
            "BRA": {
                "indicator_code": "SP.POP.TOTL",
                "country_code": "BRA",
                "values": {"2021": 209550294},
                "coverage_ratio": 1.0,
                "first_year": 2021,
                "last_year": 2021,
            },
            "DEU": {
                "indicator_code": "SP.POP.TOTL",
                "country_code": "DEU",
                "values": {"2021": 83000000},
                "coverage_ratio": 1.0,
                "first_year": 2021,
                "last_year": 2021,
            },
        }
    )

    with (
        patch.object(worldbank, "get_redis", return_value=redis_mock),
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch.object(worldbank, "fetch_indicator_multi", multi_mock),
    ):
        results = await get_cached_or_fetch_many("SP.POP.TOTL", ["PRT", "BRA", "DEU"])

    multi_mock.assert_awaited_once_with("SP.POP.TOTL", ["BRA", "DEU"], date_range=None, mrnev=None)
    assert [r["country_code"] for r in results] == ["PRT", "BRA", "DEU"]
    assert session.add.call_count == 2  # one DataSnapshot per missing country
    assert session.execute.await_count == 2  # one ApiCache upsert per missing country


@pytest.mark.asyncio
async def test_get_cached_or_fetch_many_preserves_requested_order():
    redis_mock = MagicMock()
    redis_mock.get = AsyncMock(return_value=None)
    redis_mock.set = AsyncMock()

    session = MagicMock()
    session.scalars = AsyncMock(return_value=MagicMock(all=MagicMock(return_value=[])))
    session.commit = AsyncMock()
    session.execute = AsyncMock()

    multi_mock = AsyncMock(
        return_value={
            "DEU": {
                "indicator_code": "SP.POP.TOTL",
                "country_code": "DEU",
                "values": {},
                "coverage_ratio": 0.0,
                "first_year": None,
                "last_year": None,
            },
            "BRA": {
                "indicator_code": "SP.POP.TOTL",
                "country_code": "BRA",
                "values": {},
                "coverage_ratio": 0.0,
                "first_year": None,
                "last_year": None,
            },
            "PRT": {
                "indicator_code": "SP.POP.TOTL",
                "country_code": "PRT",
                "values": {},
                "coverage_ratio": 0.0,
                "first_year": None,
                "last_year": None,
            },
        }
    )

    with (
        patch.object(worldbank, "get_redis", return_value=redis_mock),
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch.object(worldbank, "fetch_indicator_multi", multi_mock),
    ):
        results = await get_cached_or_fetch_many("SP.POP.TOTL", ["PRT", "BRA", "DEU"])

    assert [r["country_code"] for r in results] == ["PRT", "BRA", "DEU"]


def test_coverage_is_rounded_where_it_is_computed():
    """0.5151515151515151 reached a user verbatim (ADR 92). Rounded at the
    single point of computation so the snapshot, the cache, the bundle and
    the model all hold the same number — rounding later, for display, would
    create two versions of one value."""
    from src.tools.worldbank import _coverage

    assert _coverage(17, 33) == 0.515
    assert _coverage(0, 33) == 0.0
    assert _coverage(33, 33) == 1.0
    assert _coverage(5, 0) == 0.0  # empty series never divides by zero


@pytest.mark.asyncio
async def test_the_reconciliation_only_touches_rows_of_its_own_role():
    """O defeito que o utilizador apontou (ADR 177): a reconciliação trata a
    lista como o catálogo desejado COMPLETO e apaga o resto. Sem o filtro por
    papel, sincronizar os 80 indicadores ESG apagava os denominadores no dia 2
    de cada mês — eles não estão, nem devem estar, no esg_indicators.json."""
    session = MagicMock()
    session.commit = AsyncMock()
    session.scalars = AsyncMock(return_value=[])
    session.delete = AsyncMock()

    with (
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch("httpx.AsyncClient", _fake_client([])),
    ):
        await ingest_indicator_catalog([], role="esg")

    # A query dos órfãos leva DUAS condições: o papel e a ausência da lista.
    consulta = str(session.scalars.await_args.args[0])
    assert "role" in consulta
    assert "NOT IN" in consulta.upper()


@pytest.mark.asyncio
async def test_a_denominator_is_ingested_with_its_own_role():
    session = MagicMock()
    session.commit = AsyncMock()
    session.scalar = AsyncMock(return_value=None)
    session.scalars = AsyncMock(return_value=[])
    session.add = MagicMock()

    with (
        patch.object(
            worldbank, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
        ),
        patch(
            "httpx.AsyncClient",
            _fake_client(
                [
                    _FakeResponse(
                        [
                            {"page": 1, "pages": 1, "per_page": "50", "total": 1},
                            [
                                {
                                    "id": "SP.POP.TOTL",
                                    "name": "Population, total",
                                    "source": {"id": "2", "value": "WDI"},
                                }
                            ],
                        ]
                    ),
                    _FakeResponse(RICH_METADATA_PAYLOAD),
                ]
            ),
        ),
    ):
        await ingest_indicator_catalog(["SP.POP.TOTL"], role="denominator")

    inserida = session.add.call_args.args[0]
    assert inserida.indicator_code == "SP.POP.TOTL"
    assert inserida.role == "denominator"


def test_the_latest_year_is_the_latest_with_data_not_an_empty_api_row():
    """Medido ao vivo (ADR 182): a API devolve linhas para o ano corrente com
    `value: null` muito antes de alguém reportar, e `max()` escolhia-as. Um
    pedido entre Vietname e Brasil sem ano explícito resolvia para 2025, com
    cobertura 0.0, e o agente respondia que a série não tinha dados — com 2024
    presente para os dois."""
    by_year = {
        2022: {"VNM": 4.96, "BRA": 6.08},
        2024: {"VNM": 5.79, "BRA": 6.13},
        2025: {"VNM": None, "BRA": None},
    }

    ano, valores, cobertura = worldbank._pick_common_year(by_year, ["VNM", "BRA"])

    assert ano == 2024
    assert cobertura == 1.0
    assert valores == {"VNM": 5.79, "BRA": 6.13}


def test_a_year_with_partial_data_is_still_the_latest_year():
    """A garantia antiga fica intacta: não se recua para encontrar melhor
    cobertura. Um ano com UM país reportado é um ano com dados, e a cobertura
    real (0.5) é o que se reporta."""
    by_year = {
        2022: {"VNM": 4.96, "BRA": 6.08},
        2024: {"VNM": 5.79, "BRA": None},
    }

    ano, _, cobertura = worldbank._pick_common_year(by_year, ["VNM", "BRA"])

    assert ano == 2024
    assert cobertura == 0.5


def test_a_requested_year_with_no_data_still_reports_itself():
    by_year = {2022: {"VNM": 4.96}}

    ano, _, cobertura = worldbank._pick_common_year(by_year, ["VNM"], requested_year=2030)

    assert (ano, cobertura) == (2030, 0.0)


def test_the_cache_switch_is_read_per_call_and_defaults_to_on(monkeypatch):
    """A proposta (§7) exige CACHE_ENABLED=false na avaliação e o interruptor
    nunca existiu — as prioridades falavam dele como se existisse. Medido
    (ADR 182): uma entrada escrita ANTES de uma correção continuava a servir o
    ano errado às corridas, e o código corrigido não chegava ao resultado."""
    monkeypatch.delenv("CACHE_ENABLED", raising=False)
    assert worldbank.cache_enabled() is True

    for valor in ("false", "FALSE", "0", "no", " false "):
        monkeypatch.setenv("CACHE_ENABLED", valor)
        assert worldbank.cache_enabled() is False, valor

    for valor in ("true", "1", "yes", "qualquer-coisa"):
        monkeypatch.setenv("CACHE_ENABLED", valor)
        assert worldbank.cache_enabled() is True, valor


@pytest.mark.asyncio
async def test_with_the_cache_off_a_stored_entry_is_ignored_and_rewritten(monkeypatch):
    """As ESCRITAS ficam ligadas de propósito: uma corrida com leitura desligada
    deixa o cache mais correto do que o encontrou, em vez de o deixar envenenado
    para a corrida seguinte. É o que resolve o problema sem apagar nada."""
    monkeypatch.setenv("CACHE_ENABLED", "false")
    redis = AsyncMock()
    # O que está guardado é o valor ERRADO de antes da correção.
    redis.get = AsyncMock(return_value=json.dumps({"values": {"BRA": None}, "year": 2025}))
    monkeypatch.setattr(worldbank, "get_redis", lambda: redis)

    da_api = {2024: {"BRA": 6.13}, 2025: {"BRA": None}}
    monkeypatch.setattr(worldbank, "fetch_indicator_bulk", AsyncMock(return_value=da_api))

    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)
    session.commit = AsyncMock()
    session.execute = AsyncMock()
    monkeypatch.setattr(worldbank, "get_session_factory", lambda: lambda: _FakeSessionCM(session))

    valores, ano, cobertura, cache_hit, _ = await worldbank.get_cached_or_fetch_bulk(
        "EN.GHG.ALL.PC.CE.AR5", ["BRA"], requested_year=None
    )

    assert (ano, cobertura, cache_hit) == (2024, 1.0, False)
    assert valores == {"BRA": 6.13}
    # E reescreveu: a entrada envenenada deixa de o estar.
    assert redis.set.await_count >= 1


# --- países NOMEADOS pedem um ano em que a comparação exista (ADR 197) ---


def test_named_countries_get_the_latest_year_they_all_have():
    """Medido no D-06: a Polónia tem 2024, a África do Sul não, e 2023 está
    presente para ambas. Com `any` o ano era 2024, o modelo recebia uma série sem
    o valor da África do Sul e respondia — corretamente — que não podia calcular
    a diferença. Nomear dois países é pedir DOIS valores."""
    by_year = {
        2023: {"ZAF": 81.6, "POL": 60.1},
        2024: {"ZAF": None, "POL": 55.88},
    }

    year, values, coverage_ratio = _pick_common_year(by_year, ["ZAF", "POL"], require_all=True)

    assert year == 2023
    assert values == {"ZAF": 81.6, "POL": 60.1}
    assert coverage_ratio == 1.0


def test_a_region_keeps_the_latest_year_with_its_real_coverage():
    """Sem `require_all` nada muda: para uma região ou para o universo, a
    cobertura parcial do ano mais recente é o retrato honesto, e exigir que todos
    tenham reportado recuaria anos (invariante #4)."""
    by_year = {
        2023: {"ZAF": 81.6, "POL": 60.1},
        2024: {"ZAF": None, "POL": 55.88},
    }

    year, _, coverage_ratio = _pick_common_year(by_year, ["ZAF", "POL"])

    assert year == 2024
    assert coverage_ratio == 0.5


def test_named_countries_with_no_complete_year_still_get_an_answer():
    """Se nenhum ano serve os dois, não se devolve nada: volta-se à regra geral e
    reporta-se a cobertura real. Melhor um retrato incompleto e marcado como tal
    do que um silêncio."""
    by_year = {
        2023: {"ZAF": 81.6, "POL": None},
        2024: {"ZAF": None, "POL": 55.88},
    }

    year, _, coverage_ratio = _pick_common_year(by_year, ["ZAF", "POL"], require_all=True)

    assert year == 2024
    assert coverage_ratio == 0.5


@pytest.mark.asyncio
async def test_with_the_cache_off_the_many_path_does_not_read_postgres(monkeypatch):
    """ADR 393: the multi-country path served Postgres rows with reading off."""
    monkeypatch.setenv("CACHE_ENABLED", "false")
    redis = AsyncMock()
    monkeypatch.setattr(worldbank, "get_redis", lambda: redis)
    session = MagicMock()
    session.scalars = AsyncMock()
    session.commit = AsyncMock()
    session.execute = AsyncMock()
    monkeypatch.setattr(worldbank, "get_session_factory", lambda: lambda: _FakeSessionCM(session))
    da_api = {
        "BRA": {
            "indicator_code": "SP.POP.TOTL",
            "country_code": "BRA",
            "values": {"2021": 1.0},
            "coverage_ratio": 1.0,
            "first_year": 2021,
            "last_year": 2021,
        }
    }
    monkeypatch.setattr(worldbank, "fetch_indicator_multi", AsyncMock(return_value=da_api))

    [resultado] = await worldbank.get_cached_or_fetch_many("SP.POP.TOTL", ["BRA"])

    session.scalars.assert_not_awaited()
    assert resultado["cache_hit"] is False


def _client_que_regista_o_timeout(vistos):
    class _Client:
        def __init__(self, *args, timeout=None, **kwargs):
            vistos.append(timeout)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            return _FakeResponse(SUCCESS_PAYLOAD)

    return _Client


@pytest.mark.asyncio
async def test_uma_serie_de_poucos_paises_espera_pouco():
    """ADR 424: duas tentativas penduradas de 8 s custaram 21 s a uma pergunta."""
    vistos: list = []
    with patch("httpx.AsyncClient", _client_que_regista_o_timeout(vistos)):
        await fetch_indicator("SP.POP.TOTL", "BR")
        await worldbank.fetch_indicator_multi("SP.POP.TOTL", ["BRA", "PRT"])
        await worldbank.fetch_indicator_multi("SP.POP.TOTL", [f"C{i:02d}" for i in range(12)])
    assert vistos == [
        worldbank.SERIES_TIMEOUT_SECONDS,
        worldbank.SERIES_TIMEOUT_SECONDS,
        worldbank.REQUEST_TIMEOUT_SECONDS,
    ]

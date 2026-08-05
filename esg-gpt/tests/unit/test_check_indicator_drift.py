"""Unit tests for scripts/check_indicator_drift.py.

Mocks both the live source=75 fetch and the committed JSON read/write —
never touches the real esg_indicators.json or the network.
"""

from unittest.mock import AsyncMock, patch

import pytest

from scripts import check_indicator_drift


@pytest.fixture(autouse=True)
def _clean_report():
    check_indicator_drift.REPORT_PATH.unlink(missing_ok=True)
    yield
    check_indicator_drift.REPORT_PATH.unlink(missing_ok=True)


@pytest.mark.asyncio
async def test_no_drift_when_lists_match():
    committed = {"SP.POP.TOTL": "Population, total"}
    live = dict(committed)
    with (
        patch.object(check_indicator_drift, "fetch_live_codes", AsyncMock(return_value=live)),
        patch.object(check_indicator_drift, "load_committed", return_value=committed),
        patch.object(check_indicator_drift, "write_committed") as write_mock,
    ):
        await check_indicator_drift.main()
    write_mock.assert_not_called()
    assert not check_indicator_drift.REPORT_PATH.exists()


@pytest.mark.asyncio
async def test_new_indicator_added_to_committed_list():
    committed = {"SP.POP.TOTL": "Population, total"}
    live = {**committed, "XX.NEW.CODE": "Brand new indicator"}
    with (
        patch.object(check_indicator_drift, "fetch_live_codes", AsyncMock(return_value=live)),
        patch.object(check_indicator_drift, "load_committed", return_value=committed),
        patch.object(check_indicator_drift, "write_committed") as write_mock,
    ):
        await check_indicator_drift.main()
    write_mock.assert_called_once()
    (written,) = write_mock.call_args[0]
    assert written == {"SP.POP.TOTL": "Population, total", "XX.NEW.CODE": "Brand new indicator"}
    assert check_indicator_drift.REPORT_PATH.exists()
    content = check_indicator_drift.REPORT_PATH.read_text()
    assert "XX.NEW.CODE" in content
    assert "Added (1)" in content


@pytest.mark.asyncio
async def test_indicator_removed_from_committed_list():
    committed = {"SP.POP.TOTL": "Population, total", "OLD.CODE": "Archived indicator"}
    live = {"SP.POP.TOTL": "Population, total"}
    with (
        patch.object(check_indicator_drift, "fetch_live_codes", AsyncMock(return_value=live)),
        patch.object(check_indicator_drift, "load_committed", return_value=committed),
        patch.object(check_indicator_drift, "write_committed") as write_mock,
    ):
        await check_indicator_drift.main()
    write_mock.assert_called_once()
    (written,) = write_mock.call_args[0]
    assert written == {"SP.POP.TOTL": "Population, total"}
    content = check_indicator_drift.REPORT_PATH.read_text()
    assert "Removed (1)" in content
    assert "OLD.CODE" in content


@pytest.mark.asyncio
async def test_indicator_renamed_updates_name_without_add_or_remove():
    committed = {"SP.POP.TOTL": "Population, total", "EN.GHG.CO2.RT.GDP.KD": "old name"}
    live = {**committed, "EN.GHG.CO2.RT.GDP.KD": "new name"}
    with (
        patch.object(check_indicator_drift, "fetch_live_codes", AsyncMock(return_value=live)),
        patch.object(check_indicator_drift, "load_committed", return_value=committed),
        patch.object(check_indicator_drift, "write_committed") as write_mock,
    ):
        await check_indicator_drift.main()
    write_mock.assert_called_once()
    (written,) = write_mock.call_args[0]
    assert written["EN.GHG.CO2.RT.GDP.KD"] == "new name"
    assert set(written) == set(committed)  # no code added or removed
    content = check_indicator_drift.REPORT_PATH.read_text()
    assert "Renamed (1)" in content
    assert "old name" in content and "new name" in content


@pytest.mark.asyncio
async def test_stale_report_cleared_when_drift_resolves():
    check_indicator_drift.REPORT_PATH.write_text("stale report from a previous run")
    committed = {"SP.POP.TOTL": "Population, total"}
    live = dict(committed)
    with (
        patch.object(check_indicator_drift, "fetch_live_codes", AsyncMock(return_value=live)),
        patch.object(check_indicator_drift, "load_committed", return_value=committed),
        patch.object(check_indicator_drift, "write_committed"),
    ):
        await check_indicator_drift.main()
    assert not check_indicator_drift.REPORT_PATH.exists()

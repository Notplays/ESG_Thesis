"""Unit tests for src/agents/verifier.py — the reformulated H1 mechanism
(VERIFY_NUMBERS_ENABLED) for the LLM-first tool-calling architecture.

`_verify_enabled` is a module-level cache (same pattern as
src/tools/llm.py's `_client`/`_model` for LLM_PROVIDER) — tests set it
directly instead of going through env vars + import order, same rationale
as any other lazy-singleton cache in this codebase.
"""

import pytest

from src.agents import verifier
from src.models.state import ESGQueryState


@pytest.fixture(autouse=True)
def _reset_verify_cache():
    verifier._verify_enabled = None
    yield
    verifier._verify_enabled = None


def _base_state(**overrides) -> ESGQueryState:
    state = {
        "trace_id": "trace-1",
        "final_answer": "Portugal's CO2 emissions per capita were 4.2 in 2021.",
        "cited_values": [],
        "tool_call_results": {},
    }
    state.update(overrides)
    return state


@pytest.mark.asyncio
async def test_final_answer_none_returns_empty_report():
    verifier._verify_enabled = True
    cited_values = [{"value": 1.0, "source_tool_call_id": "x"}]
    state = _base_state(final_answer=None, cited_values=cited_values)

    result = await verifier.run(state)

    report = result["verification"]
    assert report.checked_count == 0
    assert report.enabled is True


@pytest.mark.asyncio
async def test_no_cited_values_returns_empty_report():
    verifier._verify_enabled = True
    result = await verifier.run(_base_state(cited_values=[]))

    assert result["verification"].checked_count == 0


@pytest.mark.asyncio
async def test_disabled_skips_checking_entirely(monkeypatch):
    monkeypatch.delenv("VERIFY_NUMBERS_ENABLED", raising=False)
    verifier._verify_enabled = False
    cited = [{"value": 999.0, "source_tool_call_id": "call_1"}]  # would fail a real check
    state = _base_state(cited_values=cited, tool_call_results={"call_1": {"output": 4.2}})

    result = await verifier.run(state)

    report = result["verification"]
    assert report.enabled is False
    assert report.checked_count == 1
    assert report.verified_count == 0
    assert result["cited_values"] == cited  # untouched


@pytest.mark.asyncio
async def test_verified_when_claimed_value_matches_real_number():
    verifier._verify_enabled = True
    state = _base_state(
        cited_values=[{"value": 4.2, "source_tool_call_id": "call_1"}],
        tool_call_results={"call_1": {"output": 4.2}},
    )

    result = await verifier.run(state)

    report = result["verification"]
    assert report.verified_count == 1
    assert report.corrected_count == 0
    assert result["cited_values"][0]["verified"] is True


@pytest.mark.asyncio
async def test_corrects_when_primary_value_available_and_claim_diverges():
    verifier._verify_enabled = True
    state = _base_state(
        cited_values=[{"value": 999.0, "source_tool_call_id": "call_1"}],
        tool_call_results={"call_1": {"output": 4.2}},
    )

    result = await verifier.run(state)

    report = result["verification"]
    assert report.corrected_count == 1
    expected_correction = {
        "source_tool_call_id": "call_1",
        "claimed": 999.0,
        "actual": 4.2,
        # None: the model wrote this number straight into the prose rather
        # than citing it through a {vN} placeholder — report.py uses this
        # to decide whether the reader ever saw the wrong figure.
        "placeholder": None,
    }
    assert report.corrections == [expected_correction]
    assert result["cited_values"][0]["value"] == 4.2
    assert result["cited_values"][0]["verified"] is True


@pytest.mark.asyncio
async def test_corrects_when_source_has_explicit_null_error_key():
    """Live-found bug: AnalysisResult.model_dump() (run_analysis) ALWAYS has
    an "error" key, even on success (value None) — unlike fetch_*/resolve_*,
    which omit it entirely when they succeed. `"error" in source` classified
    this as an unusable source even on success; the VALUE (`.get("error")`)
    must decide, never key presence.

    Since ADR 103 this citation takes the construction path — it names a
    run_analysis result, and a computed value is addressed by its own call.
    The bug guarded here is unchanged: `resolve()` also gives up only when
    `error` holds a value, so an `error: None` must still not block it. What
    changed is the mechanism, hence the counters."""
    verifier._verify_enabled = True
    state = _base_state(
        cited_values=[{"value": 999.0, "source_tool_call_id": "call_1"}],
        tool_call_results={
            "call_1": {
                "code": "result = 4.2",
                "output": 4.2,
                "stdout": "",
                "error": None,
                "method_description": "",
                "formula": "",
                "formula_with_values": "",
            }
        },
    )

    result = await verifier.run(state)

    report = result["verification"]
    assert report.reference_resolved_count == 1
    # The model typed 999.0; the reader sees the result's own number.
    assert report.reference_mismatch_count == 1
    assert report.corrected_count == 0
    assert result["cited_values"][0]["value"] == 4.2


@pytest.mark.asyncio
async def test_corrects_from_single_non_null_bundle_value():
    verifier._verify_enabled = True
    bundle = {
        "indicator_code": "EN.ATM.CO2E.PC",
        "country_code": "PRT",
        "values": {"2020": None, "2021": 4.2},
    }
    state = _base_state(
        cited_values=[{"value": 5.0, "source_tool_call_id": "call_1"}],
        tool_call_results={"call_1": {"bundles": [bundle]}},
    )

    result = await verifier.run(state)

    assert result["verification"].corrected_count == 1
    assert result["cited_values"][0]["value"] == 4.2


@pytest.mark.asyncio
async def test_marks_divergent_when_no_primary_value_and_no_match():
    verifier._verify_enabled = True
    # Full multi-year series — no single unambiguous "primary" value to
    # correct to, even though 999.0 clearly does not appear in it.
    bundle = {
        "indicator_code": "EN.ATM.CO2E.PC",
        "country_code": "PRT",
        "values": {"2019": 4.0, "2020": 4.1, "2021": 4.2},
    }
    state = _base_state(
        cited_values=[{"value": 999.0, "source_tool_call_id": "call_1"}],
        tool_call_results={"call_1": {"bundles": [bundle]}},
    )

    result = await verifier.run(state)

    report = result["verification"]
    assert report.divergent_count == 1
    assert report.corrected_count == 0
    assert result["cited_values"][0]["value"] == 999.0  # left as the agent wrote it
    assert result["cited_values"][0]["verified"] is False


@pytest.mark.asyncio
async def test_verified_when_id_is_fabricated_but_value_matches_elsewhere_in_pool():
    """Live-found case: Groq cited "tool_call_id_for_fetch_indicator_data" —
    a fabricated id, not a real one — but the cited value was genuine. A
    wrong id alone must never mark a real value as unverified."""
    verifier._verify_enabled = True
    fake_id = "tool_call_id_for_fetch_indicator_data"
    state = _base_state(
        cited_values=[{"value": 3.76014625214405, "source_tool_call_id": fake_id}],
        tool_call_results={
            "call_abc123": {
                "bundles": [
                    {
                        "indicator_code": "EN.GHG.CO2.PC.CE.AR5",
                        "country_code": "PRT",
                        "values": {"2021": 3.76014625214405},
                    }
                ]
            }
        },
    )

    result = await verifier.run(state)

    report = result["verification"]
    assert report.verified_count == 1
    assert report.unverifiable_source_count == 0
    assert result["cited_values"][0]["verified"] is True
    assert result["cited_values"][0]["value"] == 3.76014625214405


@pytest.mark.asyncio
async def test_marks_unverifiable_when_source_tool_call_id_unknown():
    verifier._verify_enabled = True
    state = _base_state(cited_values=[{"value": 4.2, "source_tool_call_id": "does-not-exist"}])

    result = await verifier.run(state)

    report = result["verification"]
    assert report.unverifiable_source_count == 1
    assert result["cited_values"][0]["verified"] is False


@pytest.mark.asyncio
async def test_marks_unverifiable_when_source_is_an_error_result():
    verifier._verify_enabled = True
    state = _base_state(
        cited_values=[{"value": 4.2, "source_tool_call_id": "call_1"}],
        tool_call_results={"call_1": {"error": "api_timeout"}},
    )

    result = await verifier.run(state)

    assert result["verification"].unverifiable_source_count == 1


# --- a fabricated source_tool_call_id is repaired, not just tolerated ---


@pytest.mark.asyncio
async def test_an_invented_source_id_is_rewritten_to_the_result_that_holds_the_value():
    """Observed live: the model cited "call_5" for a value whose real
    source was "call_AmBQ...". Tolerating it kept the number honest but
    left lineage unable to resolve tool_name or data_snapshot_id — an
    answer claiming provenance it did not have."""
    state = _base_state(
        cited_values=[{"placeholder": "v1", "value": 4.637, "source_tool_call_id": "call_5"}],
        tool_call_results={
            "call_real": {
                "bundles": [
                    {"country_code": "NOR", "values": {"2025": 4.637}, "data_snapshot_id": "snap-9"}
                ]
            }
        },
    )

    result = await verifier.run(state)

    assert result["cited_values"][0]["source_tool_call_id"] == "call_real"
    assert result["cited_values"][0]["verified"] is True
    assert result["verification"].repaired_source_count == 1
    assert result["verification"].verified_count == 1


@pytest.mark.asyncio
async def test_a_correct_source_id_is_left_untouched():
    state = _base_state(
        cited_values=[{"placeholder": "v1", "value": 4.637, "source_tool_call_id": "call_real"}],
        tool_call_results={
            "call_real": {
                "bundles": [
                    {"country_code": "NOR", "values": {"2025": 4.637}, "data_snapshot_id": "snap-9"}
                ]
            }
        },
    )

    result = await verifier.run(state)

    assert result["cited_values"][0]["source_tool_call_id"] == "call_real"
    assert result["verification"].repaired_source_count == 0

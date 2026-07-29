"""Unit tests for src/agents/analysis.py (Fase 3.2, IMPLEMENTATION_PLAN.md,
ADR 39).

Patches src.tools.prompts/src.tools.sandbox at their module (not a bound
name) — same convention as tests/unit/test_structured_retrieval.py, ADR
39 caught the same mistake here before it could break mocking. Audit log
writes mocked the same way as tests/unit/test_clarification.py (no real
Postgres needed).
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agents import analysis
from src.models.contracts import (
    AnalysisResult,
    GeneratedAnalysisCode,
    IndicatorSurveyBundle,
    PopulationDataBundle,
    RawDataBundle,
    RewrittenQuestion,
)
from src.tools.prompts import LoadedPrompt


class _FakeSessionCM:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *args):
        pass


def _patched_session_factory(session):
    return patch.object(
        analysis, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
    )


def _base_state(question: str = "irrelevante", **overrides) -> dict:
    state = {
        "raw_message": question,
        "thread_id": "thread-1",
        "trace_id": "trace-1",
        "user_sub": "user-1",
        "history_window": None,
        "rewritten": RewrittenQuestion(
            standalone_question=question,
            used_history=False,
            confidence=1.0,
            interpretation_note=None,
        ),
        "question_type": "derived_analysis",
        "country_scope": "named",
        "indicator_scope": "named",
        "region_code": None,
        "region_exclusion_hint": None,
        "query_plan": None,
        "clarification": None,
        "awaiting_clarification": False,
        "compatibility_check": None,
        "raw_data": None,
        "population_data": None,
        "indicator_survey": None,
        "region_membership": None,
        "analysis_result": None,
        "context": None,
        "reranked_context": None,
        "verification": None,
        "guardrails_report": None,
        "answer_lineage": None,
        "fallback_level": "none",
        "prompt_versions": {},
        "token_usage": {},
        "status": "pending",
    }
    state.update(overrides)
    return state


def _loaded_prompt() -> LoadedPrompt:
    return LoadedPrompt(
        name="analysis_generate_code",
        version="1.0.0",
        template="q={question} shape={data_shape} data={data_json}",
    )


# --- _build_sandbox_input (pure) -------------------------------------------


def test_build_sandbox_input_raw_data():
    bundle = RawDataBundle(
        indicator_code="EN.ATM.CO2E.PC",
        country_code="PRT",
        values={"2020": 4.2, "2021": None},
        coverage_ratio=0.5,
        first_year=2020,
        last_year=2021,
        cache_hit=True,
        data_snapshot_id="snap-1",
    )
    data, shape = analysis._build_sandbox_input(_base_state(raw_data=[bundle]))

    assert data["bundles"][0]["country_code"] == "PRT"
    assert "bundles" in shape


def test_build_sandbox_input_population_data():
    bundle = PopulationDataBundle(
        indicator_code="EN.ATM.CO2E.PC",
        values={"PRT": 4.2, "ESP": 5.1},
        year=2021,
        coverage_ratio=1.0,
        cache_hit=True,
    )
    data, shape = analysis._build_sandbox_input(_base_state(population_data=bundle))

    assert data["year"] == 2021
    assert data["values"]["PRT"] == 4.2
    assert "many countries" in shape


def test_build_sandbox_input_indicator_survey():
    bundle = IndicatorSurveyBundle(
        country_code="PRT",
        values={"EN.ATM.CO2E.PC": 4.2},
        coverage_ratio=1.0,
        cache_hit=True,
    )
    data, shape = analysis._build_sandbox_input(_base_state(indicator_survey=bundle))

    assert data["country_code"] == "PRT"
    assert "many indicators" in shape


def test_build_sandbox_input_raises_when_no_bundle_present():
    with pytest.raises(ValueError, match="no raw_data/population_data/indicator_survey"):
        analysis._build_sandbox_input(_base_state())


# --- run() -------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_success_stores_result_and_leaves_fallback_level_untouched(mock_llm):
    bundle = PopulationDataBundle(
        indicator_code="EN.ATM.CO2E.PC",
        values={"PRT": 4.2, "ESP": 5.1},
        year=2021,
        coverage_ratio=1.0,
        cache_hit=True,
    )
    state = _base_state(population_data=bundle, fallback_level="partial")

    mock_llm.set_response(
        GeneratedAnalysisCode(
            code="result = 4.65",
            method_description="simple mean across countries",
            formula="(PRT + ESP) / 2",
            formula_with_values="(4.2 + 5.1) / 2 = 4.65",
        )
    )
    sandbox_result = AnalysisResult(code="result = 4.65", output=4.65, stdout="", error=None)
    session = MagicMock()

    with (
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())),
        patch("src.tools.sandbox.run_in_sandbox", AsyncMock(return_value=sandbox_result)),
        _patched_session_factory(session),
    ):
        result = await analysis.run(state)

    assert result["analysis_result"].output == 4.65
    assert result["analysis_result"].error is None
    # ADR 40 — method_description/formula/formula_with_values vêm do LLM,
    # não do sandbox.run_in_sandbox (que nunca os preenche); analysis.py
    # é quem os injeta no resultado.
    assert result["analysis_result"].method_description == "simple mean across countries"
    assert result["analysis_result"].formula == "(PRT + ESP) / 2"
    assert result["analysis_result"].formula_with_values == "(4.2 + 5.1) / 2 = 4.65"
    assert result["fallback_level"] == "partial"  # untouched by a successful run
    assert result["prompt_versions"] == {"analysis": "analysis_generate_code:1.0.0"}
    assert result["token_usage"]["analysis"] == 0

    session.add.assert_called_once()
    added = session.add.call_args[0][0]
    assert added.event_type == "analysis_completed"
    assert added.trace_id == "trace-1"
    assert added.details["method_description"] == "simple mean across countries"
    assert added.details["formula_with_values"] == "(4.2 + 5.1) / 2 = 4.65"


@pytest.mark.asyncio
async def test_run_sandbox_error_sets_no_answer_and_audits_sandbox_error(mock_llm):
    bundle = PopulationDataBundle(
        indicator_code="EN.ATM.CO2E.PC",
        values={"PRT": 4.2},
        year=2021,
        coverage_ratio=1.0,
        cache_hit=True,
    )
    state = _base_state(population_data=bundle, fallback_level="none")

    mock_llm.set_response(
        GeneratedAnalysisCode(
            code="result = 1 / 0",
            method_description="share of PRT over total",
            formula="PRT / total",
            formula_with_values="4.2 / 0 = undefined",
        )
    )
    sandbox_result = AnalysisResult(
        code="result = 1 / 0", output=None, stdout="", error="ZeroDivisionError: division by zero"
    )
    session = MagicMock()

    with (
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())),
        patch("src.tools.sandbox.run_in_sandbox", AsyncMock(return_value=sandbox_result)),
        _patched_session_factory(session),
    ):
        result = await analysis.run(state)

    assert result["analysis_result"].error == "ZeroDivisionError: division by zero"
    # method_description is generated together with the code, before
    # sandbox execution — still populated even when execution fails.
    assert result["analysis_result"].method_description == "share of PRT over total"
    assert result["fallback_level"] == "no_answer"


@pytest.mark.asyncio
async def test_run_sandbox_error_with_full_coverage_leaves_coverage_ratio_untouched(mock_llm):
    """coverage_ratio (structured_retrieval.py) and a sandbox calculation
    error (e.g. ZeroDivisionError) are orthogonal signals — coverage_ratio
    measures whether the FETCH found data, not whether a later calculation
    over that data is defined. A bundle with coverage_ratio=1.0 (both
    values present, one of them legitimately 0.0) can still fail here;
    the bundle itself is never touched by that failure, only
    state["fallback_level"] reflects it (verified live: EN.ATM.CO2E.PC/BRA
    2010=0.0, 2021=15.0 -> ZeroDivisionError from the LLM's own generated
    growth-rate code, no defensive zero-check written)."""
    bundle = RawDataBundle(
        indicator_code="EN.ATM.CO2E.PC",
        country_code="BRA",
        values={"2010": 0.0, "2021": 15.0},
        coverage_ratio=1.0,
        first_year=2010,
        last_year=2021,
        cache_hit=True,
        data_snapshot_id="snap-1",
    )
    state = _base_state(raw_data=[bundle], fallback_level="none")

    mock_llm.set_response(
        GeneratedAnalysisCode(
            code=(
                "result = (data['bundles'][0]['values']['2021'] - "
                "data['bundles'][0]['values']['2010']) / "
                "data['bundles'][0]['values']['2010'] * 100"
            ),
            method_description="total percentage change from 2010 to 2021",
            formula="(valor de 2021 - valor de 2010) / valor de 2010 * 100",
            formula_with_values="(15.0 - 0.0) / 0.0 * 100 = undefined",
        )
    )
    sandbox_result = AnalysisResult(
        code="irrelevant", output=None, stdout="", error="ZeroDivisionError: float division by zero"
    )
    session = MagicMock()

    with (
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())),
        patch("src.tools.sandbox.run_in_sandbox", AsyncMock(return_value=sandbox_result)),
        _patched_session_factory(session),
    ):
        result = await analysis.run(state)

    assert result["analysis_result"].error == "ZeroDivisionError: float division by zero"
    assert result["fallback_level"] == "no_answer"
    # the bundle that fed the (failed) calculation is untouched — data WAS
    # complete, only the arithmetic over it was undefined.
    assert result["raw_data"][0].coverage_ratio == 1.0

    session.add.assert_called_once()
    added = session.add.call_args[0][0]
    assert added.event_type == "sandbox_error"
    assert added.details["error"] == "ZeroDivisionError: float division by zero"


@pytest.mark.asyncio
async def test_run_passes_generated_code_and_data_to_sandbox(mock_llm):
    bundle = IndicatorSurveyBundle(
        country_code="PRT",
        values={"EN.ATM.CO2E.PC": 4.2},
        coverage_ratio=1.0,
        cache_hit=True,
    )
    state = _base_state(indicator_survey=bundle)

    mock_llm.set_response(
        GeneratedAnalysisCode(
            code="result = len(data['values'])",
            method_description="count of indicators with data",
            formula="count(values)",
            formula_with_values="count({'EN.ATM.CO2E.PC': 4.2}) = 1",
        )
    )
    sandbox_result = AnalysisResult(
        code="result = len(data['values'])", output=1, stdout="", error=None
    )
    session = MagicMock()

    with (
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())),
        patch(
            "src.tools.sandbox.run_in_sandbox", AsyncMock(return_value=sandbox_result)
        ) as mock_sandbox,
        _patched_session_factory(session),
    ):
        await analysis.run(state)

    mock_sandbox.assert_awaited_once()
    args, _ = mock_sandbox.call_args
    assert args[0] == "result = len(data['values'])"
    assert args[1]["country_code"] == "PRT"


@pytest.mark.asyncio
async def test_run_llm_timeout_degrades_gracefully_instead_of_propagating(mock_llm):
    """Verified live (Azure Foundry): before this, a TimeoutError from the
    code-generation call itself (before the sandbox even runs) propagated
    unhandled all the way out of graph.ainvoke() — a real production-shaped
    failure mode, not a hypothetical one. This locks in the fix: caught,
    degraded the same way sandbox_error already is, `llm_timeout` from the
    failure taxonomy (src/agents/CLAUDE.md) instead of an unhandled crash."""
    bundle = PopulationDataBundle(
        indicator_code="EN.ATM.CO2E.PC",
        values={"PRT": 4.2},
        year=2021,
        coverage_ratio=1.0,
        cache_hit=True,
    )
    state = _base_state(population_data=bundle, fallback_level="none")
    mock_llm.side_effect = TimeoutError("LLM unreachable after 2 attempts")
    session = MagicMock()

    with (
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())),
        patch("src.tools.sandbox.run_in_sandbox", AsyncMock()) as mock_sandbox,
        _patched_session_factory(session),
    ):
        result = await analysis.run(state)

    mock_sandbox.assert_not_awaited()  # never got as far as generated code to run
    assert result["analysis_result"].error.startswith("llm_timeout")
    assert result["analysis_result"].code == ""
    assert result["fallback_level"] == "no_answer"
    assert result["prompt_versions"] == {"analysis": "analysis_generate_code:1.0.0"}

    session.add.assert_called_once()
    added = session.add.call_args[0][0]
    assert added.event_type == "llm_timeout"

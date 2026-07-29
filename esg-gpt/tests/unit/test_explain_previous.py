"""Unit tests for src/agents/explain_previous.py (ADR 41, docs/decisions.md).

_known_facts is pure (no I/O) — tested directly, same reasoning as
resolution.py/clarification.py's own pure helpers: cheap to test every
branch without mocking. run() itself needs the mock_llm fixture (src/
agents/CLAUDE.md — Testing) since it still makes one call, to rephrase
the already-known facts, never to invent new ones.
"""

from unittest.mock import AsyncMock, patch

import pytest

from src.agents import explain_previous
from src.models.contracts import (
    AnalysisResult,
    ExplainPreviousAnswer,
    IndicatorSurveyBundle,
    PopulationDataBundle,
    RawDataBundle,
    RewrittenQuestion,
)
from src.tools.prompts import LoadedPrompt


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
        "question_type": "explain_previous",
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
        "final_answer": None,
        "fallback_level": "none",
        "prompt_versions": {},
        "token_usage": {},
        "status": "pending",
    }
    state.update(overrides)
    return state


def _loaded_prompt() -> LoadedPrompt:
    return LoadedPrompt(
        name="explain_previous_answer", version="1.0.0", template="q={question} facts={facts}"
    )


# --- _known_facts (pure) -------------------------------------------------


def test_known_facts_from_analysis_result():
    ar = AnalysisResult(
        code="result = 1",
        output=1,
        stdout="",
        error=None,
        method_description="total percentage change",
        formula="(b - a) / a * 100",
        formula_with_values="(15.0 - 25.0) / 25.0 * 100 = -40.0",
    )
    facts = explain_previous._known_facts(_base_state(analysis_result=ar))
    assert "total percentage change" in facts
    assert "-40.0" in facts


def test_known_facts_from_raw_data_uses_first_bundle():
    bundles = [
        RawDataBundle(
            indicator_code="EN.ATM.CO2E.PC",
            country_code="PRT",
            values={"2021": 4.2},
            coverage_ratio=1.0,
            first_year=2021,
            last_year=2021,
            cache_hit=True,
            data_snapshot_id="snap-1",
        )
    ]
    facts = explain_previous._known_facts(_base_state(raw_data=bundles))
    assert "snap-1" in facts
    assert "cache_hit=True" in facts


def test_known_facts_from_population_data():
    bundle = PopulationDataBundle(
        indicator_code="EN.ATM.CO2E.PC",
        values={"PRT": 4.2},
        year=2021,
        coverage_ratio=1.0,
        cache_hit=False,
    )
    facts = explain_previous._known_facts(_base_state(population_data=bundle))
    assert "2021" in facts
    assert "cache_hit=False" in facts


def test_known_facts_from_indicator_survey():
    bundle = IndicatorSurveyBundle(
        country_code="PRT",
        values={"EN.ATM.CO2E.PC": 4.2},
        coverage_ratio=1.0,
        cache_hit=True,
    )
    facts = explain_previous._known_facts(_base_state(indicator_survey=bundle))
    assert "coverage_ratio=1.0" in facts


def test_known_facts_nothing_to_explain_when_state_is_empty():
    facts = explain_previous._known_facts(_base_state())
    assert facts == explain_previous._NOTHING_TO_EXPLAIN


# --- run() -----------------------------------------------------------


@pytest.mark.asyncio
async def test_run_passes_known_facts_into_the_prompt_and_writes_final_answer(mock_llm):
    ar = AnalysisResult(
        code="result = 1",
        output=1,
        stdout="",
        error=None,
        method_description="total percentage change",
        formula="(b - a) / a * 100",
        formula_with_values="(15.0 - 25.0) / 25.0 * 100 = -40.0",
    )
    state = _base_state("What formula did you use?", analysis_result=ar)

    mock_llm.set_response(ExplainPreviousAnswer(answer="I used total percentage change: -40.0%."))

    with patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())):
        result = await explain_previous.run(state)

    assert result["final_answer"] == "I used total percentage change: -40.0%."
    assert result["prompt_versions"] == {"explain_previous": "explain_previous_answer:1.0.0"}
    mock_llm.assert_awaited_once()
    args, kwargs = mock_llm.call_args
    assert "total percentage change" in args[0]
    assert kwargs["response_model"] is ExplainPreviousAnswer


@pytest.mark.asyncio
async def test_run_with_nothing_to_explain_still_calls_llm_with_that_fact(mock_llm):
    state = _base_state("What formula did you use?")
    mock_llm.set_response(
        ExplainPreviousAnswer(answer="I don't have a recent calculation to explain.")
    )

    with patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())):
        result = await explain_previous.run(state)

    assert result["final_answer"] == "I don't have a recent calculation to explain."
    args, _ = mock_llm.call_args
    assert explain_previous._NOTHING_TO_EXPLAIN in args[0]

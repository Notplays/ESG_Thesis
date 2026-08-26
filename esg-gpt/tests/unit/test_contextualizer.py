"""Unit tests for src/agents/contextualizer.py (Fase 2.4, IMPLEMENTATION_PLAN.md).

Only `run()` and the pure history-capping helpers are covered here —
`confirm_low_confidence()` calls interrupt(), which needs a real compiled
graph + checkpointer to mean anything; that round trip (both confirm and
reject) is covered in tests/integration/test_contextualizer.py, mirroring
the split already used for the generic mechanism in
tests/integration/test_checkpointer.py.
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest

from src.agents import contextualizer
from src.agents.contextualizer import _cap_history, _format_history
from src.models.contracts import RewrittenQuestion, Turn
from src.tools.prompts import LoadedPrompt


def _turn(content: str, *, role: str = "user", minutes_ago: int = 0) -> Turn:
    return Turn(
        role=role,
        content=content,
        timestamp=datetime.now(UTC) - timedelta(minutes=minutes_ago),
    )


def _base_state(**overrides) -> dict:
    state = {
        "raw_message": "e a Espanha?",
        "thread_id": "thread-1",
        "trace_id": "trace-1",
        "user_sub": "user-1",
        "locale": None,
        "history_window": None,
        "rewritten": None,
        "question_type": "lookup",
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


@pytest.mark.asyncio
async def test_run_without_history_passes_message_through_unchanged():
    state = _base_state(history_window=None)

    with patch("src.tools.llm.complete", AsyncMock()) as mock_complete:
        result = await contextualizer.run(state)

    mock_complete.assert_not_awaited()
    assert result["rewritten"] == RewrittenQuestion(
        standalone_question="e a Espanha?",
        used_history=False,
        confidence=1.0,
        interpretation_note=None,
    )


@pytest.mark.asyncio
async def test_run_without_history_handles_empty_list_same_as_none():
    state = _base_state(history_window=[])

    with patch("src.tools.llm.complete", AsyncMock()) as mock_complete:
        result = await contextualizer.run(state)

    mock_complete.assert_not_awaited()
    assert result["rewritten"].used_history is False


@pytest.mark.asyncio
async def test_run_with_history_calls_llm_and_records_lineage(mock_llm):
    rewritten = RewrittenQuestion(
        standalone_question="Qual a emissão de CO2 per capita da Espanha em 2021?",
        used_history=True,
        confidence=0.9,
        interpretation_note="Inferimos continuação sobre emissões de CO2.",
    )
    mock_llm.set_response(
        rewritten, token_usage={"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}
    )

    state = _base_state(history_window=[_turn("CO2 de Portugal?"), _turn("3.9t", role="assistant")])
    loaded = LoadedPrompt(
        name="contextualizer_rewrite",
        version="1.0.0",
        template="hist: {history}\nnew: {new_message}",
    )

    with patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=loaded)):
        result = await contextualizer.run(state)

    assert result["rewritten"] == rewritten
    assert result["prompt_versions"] == {"contextualizer": "contextualizer_rewrite:1.0.0"}
    assert result["token_usage"] == {"contextualizer": 120}
    mock_llm.assert_awaited_once()
    _, kwargs = mock_llm.call_args
    assert kwargs["response_model"] is RewrittenQuestion
    assert kwargs["prompt_version"] == "contextualizer_rewrite:1.0.0"


@pytest.mark.asyncio
async def test_run_accumulates_token_usage_across_calls(mock_llm):
    rewritten = RewrittenQuestion(
        standalone_question="q", used_history=True, confidence=0.9, interpretation_note=None
    )
    mock_llm.set_response(
        rewritten, token_usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    )
    loaded = LoadedPrompt(
        name="contextualizer_rewrite", version="1.0.0", template="{history}{new_message}"
    )
    state = _base_state(
        history_window=[_turn("x")], token_usage={"contextualizer": 100, "supervisor": 50}
    )

    with patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=loaded)):
        result = await contextualizer.run(state)

    assert result["token_usage"] == {"contextualizer": 115, "supervisor": 50}


def test_cap_history_keeps_most_recent_turns_within_budget():
    big_turn_content = "x" * (
        contextualizer.HISTORY_TOKEN_BUDGET * contextualizer._CHARS_PER_TOKEN_ESTIMATE
    )
    old = _turn("old turn " + big_turn_content, minutes_ago=10)
    recent = _turn("recent turn", minutes_ago=1)

    capped = _cap_history([old, recent])

    assert capped == [recent]


def test_cap_history_always_keeps_at_least_the_last_turn():
    oversized = _turn(
        "x" * (contextualizer.HISTORY_TOKEN_BUDGET * contextualizer._CHARS_PER_TOKEN_ESTIMATE * 5)
    )

    capped = _cap_history([oversized])

    assert capped == [oversized]


def test_cap_history_keeps_everything_when_under_budget():
    turns = [_turn(f"turn {i}", minutes_ago=i) for i in range(5)]

    capped = _cap_history(turns)

    assert capped == turns


def test_format_history_renders_role_content_lines():
    turns = [_turn("olá", role="user"), _turn("oi", role="assistant")]

    formatted = _format_history(turns)

    assert formatted == "user: olá\nassistant: oi"

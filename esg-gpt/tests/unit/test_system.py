"""Unit tests for src/agents/system.py (ADR 41, docs/decisions.md).

Same mocking convention as tests/unit/test_supervisor.py — mock_llm
fixture + prompts.get_active_prompt patched at its module (src/agents/
CLAUDE.md — Testing).
"""

from unittest.mock import AsyncMock, patch

import pytest

from src.agents import system
from src.models.contracts import RewrittenQuestion, SystemAnswer
from src.tools.prompts import LoadedPrompt


def _base_state(question: str, **overrides) -> dict:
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
        "question_type": "system",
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
    return LoadedPrompt(name="system_answer", version="1.0.0", template="q={question}")


@pytest.mark.asyncio
async def test_run_writes_final_answer_and_records_prompt_version(mock_llm):
    mock_llm.set_response(SystemAnswer(answer="Olá! Sou o ESG-GPT, como posso ajudar?"))

    with patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())):
        result = await system.run(_base_state("Olá, tudo bem?"))

    assert result["final_answer"] == "Olá! Sou o ESG-GPT, como posso ajudar?"
    assert result["prompt_versions"] == {"system": "system_answer:1.0.0"}
    mock_llm.assert_awaited_once()
    _, kwargs = mock_llm.call_args
    assert kwargs["response_model"] is SystemAnswer
    assert kwargs["prompt_version"] == "system_answer:1.0.0"


@pytest.mark.asyncio
async def test_run_accumulates_token_usage(mock_llm):
    mock_llm.set_response(
        SystemAnswer(answer="I'm ESG-GPT."),
        token_usage={"prompt_tokens": 30, "completion_tokens": 12, "total_tokens": 42},
    )

    with patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())):
        result = await system.run(_base_state("What are you?", token_usage={"contextualizer": 10}))

    assert result["token_usage"] == {"contextualizer": 10, "system": 42}

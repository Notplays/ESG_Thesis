"""Integration test for the Contextualizer's interrupt()+resume path
(Fase 2.4, IMPLEMENTATION_PLAN.md). Needs the real dev Postgres — see
tests/integration/test_checkpointer.py for why this isn't mocked.

Builds a minimal 2-node graph (rewrite -> confirm, conditional on
confidence) exactly like graph.py will eventually wire it — the real graph
doesn't exist yet (other agents are still stubs). llm.complete is mocked
(deterministic, no real API call) but the checkpointer is real: the whole
point is proving the interrupt()+resume mechanics and the no-redundant-
LLM-call property (confirmed manually before writing this: a single-node
version of this agent would re-run the LLM call on every resume).
"""

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest
from langgraph.graph import END, StateGraph
from langgraph.types import Command

from src.agents import contextualizer
from src.models.contracts import RewrittenQuestion, Turn
from src.models.state import ESGQueryState
from src.tools.checkpointer import get_checkpointer
from src.tools.llm import LLMCompletion


def _base_state(thread_id: str) -> ESGQueryState:
    return {
        "raw_message": "e aquilo?",
        "thread_id": thread_id,
        "trace_id": "trace-1",
        "user_sub": "user-1",
        "history_window": [
            Turn(role="user", content="pergunta original", timestamp=datetime.now(UTC))
        ],
        "rewritten": None,
        "question_type": "lookup",
        "country_scope": "named",
        "indicator_scope": "named",
        "region_code": None,
        "region_exclusion_hint": None,
        "year": None,
        "year_range_start": None,
        "year_range_end": None,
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


def _low_confidence_completion() -> LLMCompletion:
    return LLMCompletion(
        parsed=RewrittenQuestion(
            standalone_question="pergunta ambígua reescrita",
            used_history=True,
            confidence=0.4,
            interpretation_note="talvez isto",
        ),
        model_version="mock-model",
        token_usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    )


def _build_graph(checkpointer):
    return (
        StateGraph(ESGQueryState)
        .add_node("rewrite", contextualizer.run)
        .add_node("confirm", contextualizer.confirm_low_confidence)
        .set_entry_point("rewrite")
        .add_conditional_edges(
            "rewrite",
            lambda s: (
                "confirm"
                if s["rewritten"].confidence < contextualizer.CONFIDENCE_THRESHOLD
                else END
            ),
            {"confirm": "confirm", END: END},
        )
        .add_edge("confirm", END)
        .compile(checkpointer=checkpointer)
    )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_low_confidence_confirm_keeps_the_rewrite():
    checkpointer = await get_checkpointer()
    graph = _build_graph(checkpointer)
    thread_id = f"test-ctx-confirm-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": thread_id}}

    try:
        with patch("src.tools.llm.complete", AsyncMock(return_value=_low_confidence_completion())):
            paused = await graph.ainvoke(_base_state(thread_id), config=config)
        assert "__interrupt__" in paused

        result = await graph.ainvoke(Command(resume="confirm"), config=config)

        assert result["rewritten"].standalone_question == "pergunta ambígua reescrita"
        assert result["rewritten"].used_history is True
        assert result["awaiting_clarification"] is False
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_low_confidence_reject_falls_back_to_raw_message():
    checkpointer = await get_checkpointer()
    graph = _build_graph(checkpointer)
    thread_id = f"test-ctx-reject-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": thread_id}}

    try:
        with patch("src.tools.llm.complete", AsyncMock(return_value=_low_confidence_completion())):
            await graph.ainvoke(_base_state(thread_id), config=config)

        result = await graph.ainvoke(Command(resume="reject"), config=config)

        assert result["rewritten"].standalone_question == "e aquilo?"
        assert result["rewritten"].used_history is False
        assert result["rewritten"].confidence == 1.0
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_low_confidence_path_calls_llm_exactly_once_across_resume():
    """The correctness property that motivated splitting run()/confirm_low_
    confidence() into two nodes: the LLM call must NOT repeat when the
    graph resumes from interrupt()."""
    checkpointer = await get_checkpointer()
    graph = _build_graph(checkpointer)
    thread_id = f"test-ctx-single-call-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": thread_id}}

    mock_complete = AsyncMock(return_value=_low_confidence_completion())

    try:
        with patch("src.tools.llm.complete", mock_complete):
            await graph.ainvoke(_base_state(thread_id), config=config)
            await graph.ainvoke(Command(resume="confirm"), config=config)

        mock_complete.assert_awaited_once()
    finally:
        await checkpointer.adelete_thread(thread_id)

"""Integration test for the Contextualizer's interrupt()+resume path. Needs
the real dev Postgres — see tests/integration/test_checkpointer.py for why
this isn't mocked.

Builds a minimal 2-node graph (rewrite -> confirm) mirroring the confirm/
reject fork of the real graph.py, without the downstream tool-calling nodes
— this test's only concern is the Contextualizer's own interrupt()/resume
mechanics and the no-redundant-LLM-call property (confirmed manually before
writing this: a single-node version of this agent would re-run the LLM call
on every resume), not the rest of the pipeline. graph.py's own routing
(_after_context_confirmation) has its own unit tests in test_graph.py.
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
        # locale is recomputed fresh every turn (ADR 57) — the PT-labels
        # test below patches detect_locale directly instead of relying on
        # this short raw_message clearing a real confidence threshold,
        # which stays free to be recalibrated (ADR 56) without breaking
        # this test.
        "locale": None,
        "history_window": [
            Turn(role="user", content="pergunta original", timestamp=datetime.now(UTC))
        ],
        "rewritten": None,
        "clarification": None,
        "awaiting_clarification": False,
        "messages": [],
        "iteration_count": 0,
        "pending_tool_call": None,
        "tool_call_results": {},
        "tool_call_signatures": {},
        "resolved_indicator_codes": [],
        "terminal_reason": None,
        "final_answer": None,
        "cited_values": None,
        "verification": None,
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
        with (
            patch("src.tools.llm.complete", AsyncMock(return_value=_low_confidence_completion())),
            patch("src.agents.contextualizer.detect_locale", return_value="pt"),
        ):
            paused = await graph.ainvoke(_base_state(thread_id), config=config)
        assert "__interrupt__" in paused
        # detect_locale said "pt" for this message — the clarification
        # options must match, not be hardcoded to one language regardless
        # of input.
        offered_labels = [opt["label"] for opt in paused["__interrupt__"][0].value["options"]]
        assert any("Sim, queres dizer" in label for label in offered_labels)

        result = await graph.ainvoke(Command(resume="confirm"), config=config)

        assert result["rewritten"].standalone_question == "pergunta ambígua reescrita"
        assert result["rewritten"].used_history is True
        assert result["awaiting_clarification"] is False
        assert result["terminal_reason"] is None
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_low_confidence_reject_ends_the_turn_without_reprocessing_raw_message():
    """Regression: reject used to fall back to re-running the raw message
    standalone (often incomplete without history) and continue into the
    tool-calling loop. It now ends the turn via terminal_reason instead —
    rewritten is left as whatever the LLM produced (unused downstream, since
    graph.py routes straight to verify/report on this terminal_reason)."""
    checkpointer = await get_checkpointer()
    graph = _build_graph(checkpointer)
    thread_id = f"test-ctx-reject-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": thread_id}}

    try:
        with patch("src.tools.llm.complete", AsyncMock(return_value=_low_confidence_completion())):
            await graph.ainvoke(_base_state(thread_id), config=config)

        result = await graph.ainvoke(Command(resume="reject"), config=config)

        assert result["terminal_reason"] == "context_rejected"
        assert result["awaiting_clarification"] is False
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

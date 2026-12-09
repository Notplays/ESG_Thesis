"""The two things the HTTP entry point promises, against real Postgres.

Both are silent failures, and nothing else in this suite touches either:
`tests/integration/test_orchestrator_cycle.py` builds its state by hand,
which is the exact habit ADR 84 identified as the risk — a hand-built
state carries `tool_call_results: {}` and so proves nothing about what a
real second turn inherits.

No LLM here, by design. What is under test is the state contract and the
row it leaves behind, not the model: a minimal graph over the real
checkpointer exercises LangGraph's merge semantics honestly and in
seconds, where a live two-turn conversation would add a model's
variability to a test about persistence.
"""

import uuid
from typing import Any, TypedDict

import pytest
from langgraph.graph import END, StateGraph
from sqlalchemy import select

from src.agents import report
from src.api import chat
from src.api.db import get_session_factory
from src.models.db import QuestionTrace, User
from src.tools.checkpointer import get_checkpointer


class _TurnState(TypedDict, total=False):
    raw_message: str | None
    messages: list
    tool_call_results: dict
    resolved_indicator_codes: list


async def _turn_node(state: _TurnState) -> dict:
    """Stands in for the tool-calling loop: appends to the conversation
    keys, exactly as execute_tool does."""
    seq = len(state.get("tool_call_results") or {}) + 1
    return {
        "messages": [{"role": "assistant", "content": state.get("raw_message")}],
        "tool_call_results": {**(state.get("tool_call_results") or {}), f"call_{seq}": seq},
        "resolved_indicator_codes": [*(state.get("resolved_indicator_codes") or []), "EN.ATM"],
    }


@pytest.mark.integration
@pytest.mark.asyncio
async def test_a_second_turn_inherits_the_conversation_and_resets_the_rest():
    """ADR 67 point 1 / ADR 84: the conversation keys come from the
    checkpoint and must not be resent, while `messages` must be, or
    agent_step continues the previous question's loop (invariant #5)."""
    checkpointer = await get_checkpointer()
    graph = (
        StateGraph(_TurnState)
        .add_node("turn", _turn_node)
        .set_entry_point("turn")
        .add_edge("turn", END)
        .compile(checkpointer=checkpointer)
    )
    thread_id = f"contract-{uuid.uuid4().hex[:12]}"
    config = {"configurable": {"thread_id": thread_id}}

    first = chat.ChatRequest(thread_id=thread_id, message="primeira pergunta")
    payload: Any = await chat._payload_for(
        first, checkpointer, config, user_sub="u-int", trace_id="tr-1"
    )
    assert "tool_call_results" in payload, "the first turn of a thread has nothing to inherit"
    await graph.ainvoke(
        {k: payload[k] for k in _TurnState.__annotations__ if k in payload}, config=config
    )

    second = chat.ChatRequest(thread_id=thread_id, message="segunda pergunta")
    payload = await chat._payload_for(
        second, checkpointer, config, user_sub="u-int", trace_id="tr-2"
    )
    assert not set(payload) & set(chat._CONVERSATION_KEYS)
    result = await graph.ainvoke(
        {k: payload[k] for k in _TurnState.__annotations__ if k in payload}, config=config
    )

    # Inherited across a real Postgres round trip, never resent.
    assert set(result["tool_call_results"]) == {"call_1", "call_2"}
    assert result["resolved_indicator_codes"] == ["EN.ATM", "EN.ATM"]
    # Reset, so the new question does not continue the old loop.
    assert len(result["messages"]) == 1
    assert result["messages"][0]["content"] == "segunda pergunta"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_a_turn_leaves_an_attributable_question_trace_row():
    """The row survives the checkpoint by 83 days (ADR 70 extension), so
    it has to carry who asked: `user_id` was declared from the start and
    never written, leaving every row unattributable."""
    session_factory = get_session_factory()
    user_id = f"u-{uuid.uuid4().hex[:10]}"
    trace_id = f"tr-{uuid.uuid4().hex[:12]}"
    async with session_factory() as session, session.begin():
        session.add(User(user_id=user_id, role="user", api_key_hash=f"k-{uuid.uuid4().hex}"))

    state = {
        "trace_id": trace_id,
        "thread_id": f"t-{uuid.uuid4().hex[:8]}",
        "user_sub": user_id,
        "locale": "pt",
        "raw_message": "qual a poluição do ar no Brasil?",
        "rewritten": None,
        "messages": [],
        "tool_call_results": {},
        "verification": None,
        "unservable_requests": ["faz-me um grafico"],
        "iteration_count": 3,
    }
    await report._record_question_trace(
        state, status="delivered_with_caveats", fallback_level="partial", uncovered_requests=[]
    )

    async with session_factory() as session:
        row = (
            await session.execute(select(QuestionTrace).where(QuestionTrace.trace_id == trace_id))
        ).scalar_one()

    assert row.user_id == user_id
    assert row.raw_message == "qual a poluição do ar no Brasil?"
    assert row.status == "delivered_with_caveats"
    assert row.unservable_requests == ["faz-me um grafico"]


@pytest.mark.integration
@pytest.mark.asyncio
async def test_a_failed_tool_is_recorded_as_a_failure_not_as_a_missing_tool():
    """ADR 102, against the real column: the two axes must not collapse.
    Confirmed by hand once; a query is not a test."""
    session_factory = get_session_factory()
    user_id = f"u-{uuid.uuid4().hex[:10]}"
    trace_id = f"tr-{uuid.uuid4().hex[:12]}"
    async with session_factory() as session, session.begin():
        session.add(User(user_id=user_id, role="user", api_key_hash=f"k-{uuid.uuid4().hex}"))

    state = {
        "trace_id": trace_id,
        "thread_id": f"t-{uuid.uuid4().hex[:8]}",
        "user_sub": user_id,
        "locale": "pt",
        "raw_message": "poluição do Brasil e faz-me um gráfico",
        "rewritten": None,
        "messages": [
            {
                "role": "assistant",
                "tool_calls": [{"id": "c1", "function": {"name": "fetch_indicator_data"}}],
            }
        ],
        "tool_call_results": {"c1": {"error": "api_timeout", "message": "unreachable"}},
        "verification": None,
        "unservable_requests": ["faz-me um gráfico"],
        "iteration_count": 2,
    }
    await report._record_question_trace(
        state, status="delivered_with_caveats", fallback_level="no_answer", uncovered_requests=[]
    )

    async with session_factory() as session:
        row = (
            await session.execute(select(QuestionTrace).where(QuestionTrace.trace_id == trace_id))
        ).scalar_one()

    assert row.tool_failures == ["api_timeout"]
    assert row.unservable_requests == ["faz-me um gráfico"]
    assert report.TOOL_FAILURE_AXIS[row.tool_failures[0]] == "infrastructure"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_an_unknown_user_still_leaves_a_trace_row():
    """user_id is a foreign key. Against the real constraint, because the
    regression it guards was invisible in unit tests: the write is wrapped
    in a never-fail try/except, so the row simply vanished (ADR 102)."""
    trace_id = f"tr-{uuid.uuid4().hex[:12]}"
    await report._record_question_trace(
        {
            "trace_id": trace_id,
            "thread_id": "t",
            "user_sub": f"nao-existe-{uuid.uuid4().hex[:8]}",
            "locale": "pt",
            "raw_message": "x",
            "rewritten": None,
            "messages": [],
            "tool_call_results": {},
            "verification": None,
            "unservable_requests": [],
            "iteration_count": 1,
        },
        status="verified",
        fallback_level="none",
        uncovered_requests=[],
    )

    async with get_session_factory()() as session:
        row = (
            await session.execute(select(QuestionTrace).where(QuestionTrace.trace_id == trace_id))
        ).scalar_one()

    assert row.user_id is None
    assert row.raw_message == "x"

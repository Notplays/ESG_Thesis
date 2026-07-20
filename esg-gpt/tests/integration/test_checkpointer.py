"""Integration test for src/tools/checkpointer.py (Fase 2.6,
IMPLEMENTATION_PLAN.md), proposta §5.16.

Needs the real dev Postgres (make test-integration runs with --env-file
.env against the VPS dev stack, not testcontainers — matches the existing
Makefile target). Mocking psycopg's AsyncConnectionPool + LangGraph's own
internals would prove nothing here; the whole point of this test is the
real Postgres round trip for interrupt()+resume that the rest of the
clarification mechanism (src/agents/clarification.py) is built on top of.

Uses a minimal standalone graph, not the real agent graph (src/agents/
graph.py) — the real graph's nodes (Contextualizador, Planeamento, ...)
don't exist yet. This proves the generic mechanism they'll all rely on.
"""

import uuid
from typing import TypedDict

import pytest
from langgraph.graph import END, StateGraph
from langgraph.types import Command, interrupt

from src.tools.checkpointer import get_checkpointer


class _DemoState(TypedDict):
    value: str


async def _ask_node(_state: _DemoState) -> dict:
    answer = interrupt({"question": "pick a or b", "options": ["a", "b"]})
    return {"value": answer}


@pytest.mark.integration
@pytest.mark.asyncio
async def test_interrupt_and_resume_round_trip_via_postgres():
    checkpointer = await get_checkpointer()
    graph = (
        StateGraph(_DemoState)
        .add_node("ask", _ask_node)
        .set_entry_point("ask")
        .add_edge("ask", END)
        .compile(checkpointer=checkpointer)
    )

    thread_id = f"test-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": thread_id}}

    try:
        paused = await graph.ainvoke({"value": ""}, config=config)
        assert "__interrupt__" in paused

        state = await graph.aget_state(config)
        assert state.next == ("ask",)

        resumed = await graph.ainvoke(Command(resume="a"), config=config)
        assert resumed["value"] == "a"

        state_after = await graph.aget_state(config)
        assert state_after.next == ()
    finally:
        await checkpointer.adelete_thread(thread_id)

"""Integration tests for src/agents/graph.py (Fase 2.9, IMPLEMENTATION_PLAN.md
item 9 — routing, cascata PT/EN, retoma, confinamento de histórico).

Real Postgres/Qdrant/Azure Foundry/Groq — matches the rest of this
project's integration tests (mocking the pieces that caught real bugs
during development would defeat the point). llm.complete is mocked only
in the one test that needs a DETERMINISTIC low-confidence Contextualizer
rewrite to force its own clarification (its exact confidence score isn't
controllable against the real model) — Query Planning's own resolution in
that same test stays real, targeting "Congo" for a guaranteed genuine
ambiguity, consistent with how the rest of the suite validates the
cascade against live data.
"""

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest
from langgraph.types import Command

from src.agents.graph import RECURSION_LIMIT, build_graph
from src.models.contracts import RewrittenQuestion, Turn
from src.models.state import ESGQueryState
from src.tools.checkpointer import get_checkpointer
from src.tools.llm import LLMCompletion


def _base_state(thread_id: str, question: str, history: list[Turn] | None = None) -> ESGQueryState:
    return {
        "raw_message": question,
        "thread_id": thread_id,
        "trace_id": "trace-1",
        "user_sub": "user-1",
        "history_window": history,
        "rewritten": None,
        "question_type": "lookup",
        "query_plan": None,
        "clarification": None,
        "awaiting_clarification": False,
        "compatibility_check": None,
        "raw_data": None,
        "data_snapshot_id": None,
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


def _config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": RECURSION_LIMIT}


@pytest.mark.integration
@pytest.mark.asyncio
async def test_full_pipeline_lookup_en_no_history():
    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)
    thread_id = f"test-graph-en-{uuid.uuid4()}"

    try:
        question = "What was the CO2 emissions per capita of Portugal in 2021?"
        result = await graph.ainvoke(_base_state(thread_id, question), config=_config(thread_id))

        assert result["question_type"] == "lookup"
        assert result["rewritten"].used_history is False  # sem histórico, passou intocado
        assert result["query_plan"].countries[0].code == "PRT"
        assert "contextualizer" not in result["prompt_versions"]  # fast path, sem chamada LLM
        assert result["prompt_versions"]["supervisor"].startswith("supervisor_classify:")
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_full_pipeline_lookup_pt_with_history_rewrites_and_resolves():
    """Cascata PT + Contextualizador real (com histórico) + routing até
    ao QueryPlan, tudo na mesma execução."""
    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)
    thread_id = f"test-graph-pt-{uuid.uuid4()}"

    try:
        history = [
            Turn(
                role="user",
                content="Qual foi a emissão de CO2 per capita de Portugal em 2021?",
                timestamp=datetime.now(UTC),
            ),
            Turn(role="assistant", content="3.9 toneladas.", timestamp=datetime.now(UTC)),
        ]
        result = await graph.ainvoke(
            _base_state(thread_id, "e a Espanha?", history), config=_config(thread_id)
        )

        assert result["rewritten"].used_history is True
        assert "espanha" in result["rewritten"].standalone_question.lower()
        assert result["question_type"] == "lookup"
        assert result["query_plan"].countries[0].code == "ESP"
        assert result["query_plan"].indicators[0].code == "EN.ATM.CO2E.PC"
        assert result["prompt_versions"]["contextualizer"].startswith("contextualizer_rewrite:")
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_full_pipeline_off_topic_stops_at_supervisor():
    """Routing: off_topic nunca chega ao Planeamento de Query — sem
    query_plan, sem gastar a chamada de embeddings do fallback semântico
    (ADR 11/14)."""
    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)
    thread_id = f"test-graph-offtopic-{uuid.uuid4()}"

    try:
        result = await graph.ainvoke(
            _base_state(thread_id, "Dá-me uma receita de lasanha."), config=_config(thread_id)
        )

        assert result["question_type"] == "off_topic"
        assert result["query_plan"] is None
        assert "plan_query" not in result.get("prompt_versions", {})
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_full_pipeline_chains_context_confirmation_then_query_clarification():
    """Retoma: duas clarificações independentes (Contextualizador,
    depois Query Planning) encadeadas na mesma thread — confirma que o
    checkpointer preserva o estado certo através de múltiplos interrupts
    de agentes DIFERENTES, não só do mesmo agente (já coberto por
    tests/integration/test_query_planning.py)."""
    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)
    thread_id = f"test-graph-double-{uuid.uuid4()}"

    low_confidence_rewrite = LLMCompletion(
        parsed=RewrittenQuestion(
            standalone_question="Qual foi a emissão de CO2 per capita do Congo em 2021?",
            used_history=True,
            confidence=0.4,
            interpretation_note="talvez isto",
        ),
        model_version="mock-model",
        token_usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    )

    try:
        history = [Turn(role="user", content="x", timestamp=datetime.now(UTC))]
        with patch("src.tools.llm.complete", AsyncMock(return_value=low_confidence_rewrite)):
            paused1 = await graph.ainvoke(
                _base_state(thread_id, "e o Congo?", history), config=_config(thread_id)
            )
        assert "__interrupt__" in paused1
        first_payload = paused1["__interrupt__"][0].value
        assert first_payload["type"] == "context_confirmation"

        paused2 = await graph.ainvoke(Command(resume="confirm"), config=_config(thread_id))
        assert "__interrupt__" in paused2
        second_payload = paused2["__interrupt__"][0].value
        assert second_payload["type"] == "country_ambiguous"
        offered = {opt["value"] for opt in second_payload["options"]}
        assert {"COD", "COG"} <= offered

        final = await graph.ainvoke(Command(resume="COD"), config=_config(thread_id))

        assert final["question_type"] == "lookup"
        assert final["query_plan"].countries[0].code == "COD"
        assert final["awaiting_clarification"] is False
    finally:
        await checkpointer.adelete_thread(thread_id)

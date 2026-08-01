"""Integration test for the Query Planning interrupt()+resume path (Fase
2.5-2.7, IMPLEMENTATION_PLAN.md). Needs the real dev Postgres/Qdrant/Azure
Foundry — see tests/integration/test_checkpointer.py for why this isn't
mocked. Uses the REAL indicator_catalog (80 seeded ESG indicators) and
countries.json — this is what caught the partial_ratio/WRatio scoring
bugs documented in src/tools/resolution.py, so it stays live rather than
mocked here.

Builds a minimal 2-node graph (run -> clarify, conditional on
awaiting_clarification) exactly like graph.py will eventually wire it.
"""

import uuid
from datetime import UTC, datetime

import pytest
from langgraph.graph import END, StateGraph
from langgraph.types import Command

from src.agents import query_planning
from src.agents.clarification import NONE_OF_THESE_VALUE
from src.models.contracts import RewrittenQuestion, Turn
from src.models.state import ESGQueryState
from src.tools.checkpointer import get_checkpointer


def _base_state(thread_id: str, question: str, **overrides) -> ESGQueryState:
    state = {
        "raw_message": question,
        "thread_id": thread_id,
        "trace_id": "trace-1",
        "user_sub": "user-1",
        "history_window": [Turn(role="user", content="x", timestamp=datetime.now(UTC))],
        "rewritten": RewrittenQuestion(
            standalone_question=question,
            used_history=False,
            confidence=1.0,
            interpretation_note=None,
        ),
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
    state.update(overrides)
    return state


def _build_graph(checkpointer):
    return (
        StateGraph(ESGQueryState)
        .add_node("run", query_planning.run)
        .add_node("clarify", query_planning.clarify)
        .set_entry_point("run")
        .add_conditional_edges(
            "run",
            lambda s: "clarify" if s["awaiting_clarification"] else END,
            {"clarify": "clarify", END: END},
        )
        .add_edge("clarify", END)
        .compile(checkpointer=checkpointer)
    )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_confident_query_resolves_without_clarification():
    checkpointer = await get_checkpointer()
    graph = _build_graph(checkpointer)
    thread_id = f"test-qp-confident-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": thread_id}}

    try:
        question = "Qual foi o 'access to electricity (% of population)' de Portugal em 2021?"
        result = await graph.ainvoke(_base_state(thread_id, question), config=config)

        assert "__interrupt__" not in result
        assert result["query_plan"].indicators[0].code == "EG.ELC.ACCS.ZS"
        assert result["query_plan"].countries[0].code == "PRT"
        assert result["compatibility_check"].compatible is True
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_multi_country_question_resolves_both_without_clarification():
    """ADR 12 — mudança de âmbito: "Brasil e Índia" bate certo por
    palavras disjuntas -> duas menções distintas, ambas resolvidas, sem
    clarificação nenhuma."""
    checkpointer = await get_checkpointer()
    graph = _build_graph(checkpointer)
    thread_id = f"test-qp-multi-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": thread_id}}

    try:
        question = (
            "Compara o 'access to electricity (% of population)' entre o Brasil e a Índia em 2021."
        )
        result = await graph.ainvoke(_base_state(thread_id, question), config=config)

        assert "__interrupt__" not in result
        assert {e.code for e in result["query_plan"].countries} == {"BRA", "IND"}
        assert result["query_plan"].indicators[0].code == "EG.ELC.ACCS.ZS"
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_ambiguous_country_offers_real_congo_candidates_and_resolves_on_resume():
    checkpointer = await get_checkpointer()
    graph = _build_graph(checkpointer)
    thread_id = f"test-qp-country-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": thread_id}}

    try:
        question = "Qual foi o 'access to electricity (% of population)' do Congo em 2021?"
        paused = await graph.ainvoke(_base_state(thread_id, question), config=config)

        assert "__interrupt__" in paused
        payload = paused["__interrupt__"][0].value
        assert payload["type"] == "country_ambiguous"
        offered = {opt["value"] for opt in payload["options"]}
        assert {"COD", "COG"} <= offered

        result = await graph.ainvoke(Command(resume="COD"), config=config)

        assert result["query_plan"].indicators[0].code == "EG.ELC.ACCS.ZS"
        assert result["query_plan"].countries[0].code == "COD"
        assert result["awaiting_clarification"] is False
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_ambiguous_country_declined_returns_clean_no_answer_state():
    """ADR 33 — "nenhuma destas" (mesma ambiguidade real do Congo) nunca
    deve rebentar com ValueError não tratado; devolve um estado terminal
    limpo em vez de tentar resolver uma entidade."""
    checkpointer = await get_checkpointer()
    graph = _build_graph(checkpointer)
    thread_id = f"test-qp-declined-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": thread_id}}

    try:
        question = "Qual foi o 'access to electricity (% of population)' do Congo em 2021?"
        paused = await graph.ainvoke(_base_state(thread_id, question), config=config)

        assert "__interrupt__" in paused
        payload = paused["__interrupt__"][0].value
        offered = {opt["value"] for opt in payload["options"]}
        assert NONE_OF_THESE_VALUE in offered

        result = await graph.ainvoke(Command(resume=NONE_OF_THESE_VALUE), config=config)

        assert result["query_plan"] is None
        assert result["awaiting_clarification"] is False
        assert result["clarification"] is None
        assert result["fallback_level"] == "no_answer"
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_double_ambiguity_chains_two_interrupts_in_one_clarify_call():
    """indicador vago (cai para semântico e continua ambíguo) E país
    ambíguo ("Congo") na mesma pergunta — clarify() encadeia um segundo
    interrupt() dentro da mesma execução em vez de precisar de um loop no
    grafo (ver docstring de src/agents/query_planning.py)."""
    checkpointer = await get_checkpointer()
    graph = _build_graph(checkpointer)
    thread_id = f"test-qp-double-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": thread_id}}

    try:
        question = "Qual foi o valor do indicador de população total para o Congo em 2021?"
        paused = await graph.ainvoke(_base_state(thread_id, question), config=config)
        assert "__interrupt__" in paused
        first_payload = paused["__interrupt__"][0].value
        assert first_payload["type"] == "indicator_ambiguous"
        first_choice = first_payload["options"][0]["value"]

        second = await graph.ainvoke(Command(resume=first_choice), config=config)
        assert "__interrupt__" in second
        second_payload = second["__interrupt__"][0].value
        assert second_payload["type"] == "country_ambiguous"
        offered = {opt["value"] for opt in second_payload["options"]}
        assert {"COD", "COG"} <= offered

        final = await graph.ainvoke(Command(resume="COG"), config=config)
        assert final["query_plan"].indicators[0].code == first_choice
        assert final["query_plan"].countries[0].code == "COG"
        assert final["awaiting_clarification"] is False
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_invalid_region_code_offers_real_region_candidates_and_resolves_on_resume():
    """ADR 29 — defesa em profundidade: region_code fora da lista real
    (simulado aqui diretamente no state, já que nunca observado vindo do
    Supervisor) nunca chega a regions.get_region_members (KeyError não
    tratado) — vira um interrupt() real com a lista de regiões
    verdadeiras, resolvido no resume como qualquer outra ambiguidade."""
    checkpointer = await get_checkpointer()
    graph = _build_graph(checkpointer)
    thread_id = f"test-qp-region-invalid-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": thread_id}}

    try:
        question = "Qual foi o 'access to electricity (% of population)' médio na Eropa em 2021?"
        paused = await graph.ainvoke(
            _base_state(
                thread_id, question, country_scope="region", region_code="NOT_A_REAL_REGION"
            ),
            config=config,
        )

        assert "__interrupt__" in paused
        payload = paused["__interrupt__"][0].value
        assert payload["type"] == "country_ambiguous"
        offered = {opt["value"] for opt in payload["options"]}
        assert "EU" in offered

        result = await graph.ainvoke(Command(resume="EU"), config=config)

        assert result["query_plan"].country_scope == "region"
        assert result["query_plan"].region_code == "EU"
        assert result["query_plan"].countries == []
        assert result["awaiting_clarification"] is False
    finally:
        await checkpointer.adelete_thread(thread_id)

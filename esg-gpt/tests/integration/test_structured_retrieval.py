"""Integration test for the Structured Retrieval interrupt()+resume path
(Fase 2.11, IMPLEMENTATION_PLAN.md — ADR 22). Real Postgres/Redis/World
Bank API — see tests/integration/test_checkpointer.py for why this isn't
mocked.

Builds a minimal 2-node graph (run -> confirm_low_coverage, conditional on
awaiting_clarification), same convention as
tests/integration/test_query_planning.py. Congo, Dem. Rep. (COD) has real
coverage_ratio <0.5 for "access to electricity (% of population)" — same
live case already used in tests/integration/test_graph.py's chained
clarification test, confirmed here in isolation.
"""

import uuid

import pytest
from langgraph.graph import END, StateGraph
from langgraph.types import Command

from src.agents import structured_retrieval
from src.models.contracts import QueryPlan, ResolvedEntity
from src.models.state import ESGQueryState
from src.tools.checkpointer import get_checkpointer


def _base_state(thread_id: str, plan: QueryPlan) -> ESGQueryState:
    return {
        "raw_message": "irrelevante para este agente",
        "thread_id": thread_id,
        "trace_id": "trace-1",
        "user_sub": "user-1",
        "history_window": None,
        "rewritten": None,
        "question_type": "lookup",
        "country_scope": "named",
        "indicator_scope": "named",
        "region_code": None,
        "region_exclusion_hint": None,
        "year": None,
        "year_range_start": None,
        "year_range_end": None,
        "query_plan": plan,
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


def _plan(indicator_code: str, country_code: str) -> QueryPlan:
    return QueryPlan(
        indicators=[
            ResolvedEntity(code=indicator_code, resolution_method="exact", score=1.0, margin=1.0)
        ],
        countries=[
            ResolvedEntity(code=country_code, resolution_method="exact", score=1.0, margin=1.0)
        ],
    )


def _plan_survey(country_code: str) -> QueryPlan:
    return QueryPlan(
        indicators=[],
        countries=[
            ResolvedEntity(code=country_code, resolution_method="exact", score=1.0, margin=1.0)
        ],
        indicator_scope="all",
    )


def _plan_membership(region_code: str) -> QueryPlan:
    return QueryPlan(
        indicators=[],
        countries=[],
        indicator_scope="none",
        country_scope="region",
        region_code=region_code,
    )


def _build_graph(checkpointer):
    return (
        StateGraph(ESGQueryState)
        .add_node("run", structured_retrieval.run)
        .add_node("confirm", structured_retrieval.confirm_low_coverage)
        .set_entry_point("run")
        .add_conditional_edges(
            "run",
            lambda s: "confirm" if s["awaiting_clarification"] else END,
            {"confirm": "confirm", END: END},
        )
        .add_edge("confirm", END)
        .compile(checkpointer=checkpointer)
    )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_full_coverage_country_resolves_without_clarification():
    checkpointer = await get_checkpointer()
    graph = _build_graph(checkpointer)
    thread_id = f"test-sr-full-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": thread_id}}

    try:
        plan = _plan("EG.ELC.ACCS.ZS", "PRT")
        result = await graph.ainvoke(_base_state(thread_id, plan), config=config)

        assert "__interrupt__" not in result
        assert result["fallback_level"] in ("none", "partial")
        assert len(result["raw_data"]) == 1
        assert result["raw_data"][0].country_code == "PRT"
        assert result["raw_data"][0].data_snapshot_id
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_low_coverage_country_triggers_clarification_and_resolves_on_resume():
    """Congo, Dem. Rep. tem coverage_ratio real <0.5 para este indicador
    (confirmado ao vivo antes de escrever este teste) — caso genuíno, não
    fabricado, tal como o resto desta suite valida a cascata contra dados
    reais."""
    checkpointer = await get_checkpointer()
    graph = _build_graph(checkpointer)
    thread_id = f"test-sr-low-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": thread_id}}

    try:
        plan = _plan("EG.ELC.ACCS.ZS", "COD")
        paused = await graph.ainvoke(_base_state(thread_id, plan), config=config)

        assert "__interrupt__" in paused
        payload = paused["__interrupt__"][0].value
        assert payload["type"] == "low_coverage"
        offered = {opt["value"] for opt in payload["options"]}
        assert offered == {"proceed", "refine"}

        result = await graph.ainvoke(Command(resume="proceed"), config=config)

        assert result["awaiting_clarification"] is False
        assert result["fallback_level"] == "partial"
        assert result["raw_data"][0].country_code == "COD"
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_low_coverage_refine_sets_no_answer():
    checkpointer = await get_checkpointer()
    graph = _build_graph(checkpointer)
    thread_id = f"test-sr-refine-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": thread_id}}

    try:
        plan = _plan("EG.ELC.ACCS.ZS", "COD")
        paused = await graph.ainvoke(_base_state(thread_id, plan), config=config)
        assert "__interrupt__" in paused

        result = await graph.ainvoke(Command(resume="refine"), config=config)

        assert result["awaiting_clarification"] is False
        assert result["fallback_level"] == "no_answer"
    finally:
        await checkpointer.adelete_thread(thread_id)


# --- ADR 28: indicator_scope="all" (sondagem por país, direção inversa do ADR 24) ---


@pytest.mark.integration
@pytest.mark.asyncio
async def test_indicator_survey_real_country_resolves_without_clarification():
    """Portugal tem cobertura real >0.5 no catálogo inteiro — sem LLM
    (não gasta quota Groq), busca real ao World Bank em paralelo
    (asyncio.gather) para todo o catálogo (82 indicadores)."""
    checkpointer = await get_checkpointer()
    graph = _build_graph(checkpointer)
    thread_id = f"test-sr-survey-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": thread_id}}

    try:
        plan = _plan_survey("PRT")
        result = await graph.ainvoke(_base_state(thread_id, plan), config=config)

        assert "__interrupt__" not in result
        survey = result["indicator_survey"]
        assert survey.country_code == "PRT"
        assert len(survey.values) > 50  # catálogo real (82 indicadores)
        assert survey.coverage_ratio > 0.5
        assert result["raw_data"] is None
    finally:
        await checkpointer.adelete_thread(thread_id)


# --- ADR 36: indicator_scope="none" ("que países há na UE") ---


@pytest.mark.integration
@pytest.mark.asyncio
async def test_region_membership_real_eu_members_no_llm():
    """regions.json/countries.json reais, sem LLM nem WB API — a EU tem
    27 membros reais, PRT tem de estar lá."""
    checkpointer = await get_checkpointer()
    graph = _build_graph(checkpointer)
    thread_id = f"test-sr-membership-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": thread_id}}

    try:
        plan = _plan_membership("EU")
        result = await graph.ainvoke(_base_state(thread_id, plan), config=config)

        assert "__interrupt__" not in result
        bundle = result["region_membership"]
        assert bundle.region_code == "EU"
        assert bundle.count == 27
        assert bundle.members["PRT"] == "Portugal"
        assert result["fallback_level"] == "none"
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_region_membership_real_income_high_no_llm():
    """Grupo de rendimento (ADR 36) — mesmo mecanismo dos blocos
    políticos, dados reais confirmados ao vivo (86 membros)."""
    checkpointer = await get_checkpointer()
    graph = _build_graph(checkpointer)
    thread_id = f"test-sr-membership-income-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": thread_id}}

    try:
        plan = _plan_membership("INCOME_HIGH")
        result = await graph.ainvoke(_base_state(thread_id, plan), config=config)

        assert "__interrupt__" not in result
        bundle = result["region_membership"]
        assert bundle.region_code == "INCOME_HIGH"
        assert bundle.count == 86
        assert bundle.members["PRT"] == "Portugal"
    finally:
        await checkpointer.adelete_thread(thread_id)

"""Integration tests for src/agents/graph.py (Fase 2.9, IMPLEMENTATION_PLAN.md
item 9 — routing, cascata PT/EN, retoma, confinamento de histórico; Fase
2.11/ADR 22 estendeu o round-trip até Structured Retrieval).

Real Postgres/Qdrant/Azure Foundry/Groq/World Bank API — matches the rest
of this project's integration tests (mocking the pieces that caught real
bugs during development would defeat the point; foi exatamente correr
isto contra a API real que revelou o ADR 23 — ponto fantasma no Qdrant a
vencer a resolução semântica). No teste da cadeia de clarificações,
llm.complete é mockado só para uma reescrita de baixa confiança
DETERMINÍSTICA do Contextualizador (a confiança exata não é controlável
contra o modelo real) — a resolução do Query Planning nesse mesmo teste
continua real, visando "Congo" para uma ambiguidade genuína garantida, e
o indicador escolhido ("access to electricity") tem cobertura real <0.5
para Congo Dem. Rep., encadeando também o interrupt de Structured
Retrieval — 3 agentes diferentes, um checkpointer só.

ADR 25: todos os testes aqui usam o fixture `llm_cassette`
(tests/fixtures/llm_cassette.py) para o Supervisor/Contextualizador —
grava a resposta REAL do LLM da primeira vez (por prompt_version+prompt),
reproduz-a depois, sem gastar tokens em corridas repetidas por motivos
não relacionados com o LLM (ex. um bug no Qdrant ou no Redis, como
aconteceu ao construir Structured Retrieval — ver ADR 23). Marcados
`@pytest.mark.live_llm`: `pytest -m "not live_llm"` salta-os todos.
Apagar o(s) ficheiro(s) em tests/fixtures/cassettes/ força uma gravação
nova (ex. depois de validar à mão que uma mudança de prompt continua
correta contra o modelo real).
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


def _config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": RECURSION_LIMIT}


@pytest.mark.integration
@pytest.mark.live_llm
@pytest.mark.asyncio
async def test_full_pipeline_lookup_en_no_history(llm_cassette):
    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)
    thread_id = f"test-graph-en-{uuid.uuid4()}"

    try:
        question = "What was the access to electricity (% of population) of Portugal in 2021?"
        result = await graph.ainvoke(_base_state(thread_id, question), config=_config(thread_id))

        assert result["question_type"] == "lookup"
        assert result["rewritten"].used_history is False  # sem histórico, passou intocado
        assert result["query_plan"].countries[0].code == "PRT"
        assert "contextualizer" not in result["prompt_versions"]  # fast path, sem chamada LLM
        assert result["prompt_versions"]["supervisor"].startswith("supervisor_classify:")
        assert len(result["raw_data"]) == 1
        bundle = result["raw_data"][0]
        assert bundle.indicator_code == "EG.ELC.ACCS.ZS"
        assert bundle.country_code == "PRT"
        assert bundle.coverage_ratio > 0.0
        assert result["fallback_level"] in ("none", "partial")
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.live_llm
@pytest.mark.asyncio
async def test_full_pipeline_lookup_pt_with_history_rewrites_and_resolves(llm_cassette):
    """Cascata PT + Contextualizador real (com histórico) + routing até
    ao QueryPlan, tudo na mesma execução."""
    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)
    thread_id = f"test-graph-pt-{uuid.uuid4()}"

    try:
        history = [
            Turn(
                role="user",
                content=(
                    "Qual foi o 'access to electricity (% of population)' de Portugal em 2021?"
                ),
                timestamp=datetime.now(UTC),
            ),
            Turn(role="assistant", content="100%.", timestamp=datetime.now(UTC)),
        ]
        result = await graph.ainvoke(
            _base_state(thread_id, "e a Espanha?", history), config=_config(thread_id)
        )

        assert result["rewritten"].used_history is True
        assert "espanha" in result["rewritten"].standalone_question.lower()
        assert result["question_type"] == "lookup"
        assert result["query_plan"].countries[0].code == "ESP"
        assert result["query_plan"].indicators[0].code == "EG.ELC.ACCS.ZS"
        assert result["prompt_versions"]["contextualizer"].startswith("contextualizer_rewrite:")
        assert len(result["raw_data"]) == 1
        assert result["raw_data"][0].country_code == "ESP"
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.live_llm
@pytest.mark.asyncio
async def test_full_pipeline_off_topic_stops_at_supervisor(llm_cassette):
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
@pytest.mark.live_llm
@pytest.mark.asyncio
async def test_full_pipeline_chains_context_confirmation_then_query_clarification(llm_cassette):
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
            standalone_question=(
                "Qual foi o 'access to electricity (% of population)' do Congo em 2021?"
            ),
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

        # Congo, Dem. Rep. tem cobertura real <0.5 para este indicador —
        # um TERCEIRO interrupt, agora de structured_retrieval, encadeado
        # com os dois anteriores (contextualizer + query_planning),
        # confirmando que o checkpointer preserva estado através de 3
        # agentes diferentes, não só 2.
        paused3 = await graph.ainvoke(Command(resume="COD"), config=_config(thread_id))
        assert "__interrupt__" in paused3
        third_payload = paused3["__interrupt__"][0].value
        assert third_payload["type"] == "low_coverage"

        final = await graph.ainvoke(Command(resume="proceed"), config=_config(thread_id))

        assert final["question_type"] == "lookup"
        assert final["query_plan"].countries[0].code == "COD"
        assert final["awaiting_clarification"] is False
        assert final["fallback_level"] == "partial"
        assert final["raw_data"][0].country_code == "COD"
    finally:
        await checkpointer.adelete_thread(thread_id)


# --- ADR 24: âmbito populacional (country_scope="all"/"region") ---


@pytest.mark.integration
@pytest.mark.live_llm
@pytest.mark.asyncio
async def test_full_pipeline_region_scope_fetches_population_bundle(llm_cassette):
    """Supervisor real classifica "média da UE" como country_scope="region"
    (v1.3.1 do prompt) — Query Planning nunca resolve país nenhum (não há
    nenhum nomeado), Structured Retrieval busca o bundle em lote para os
    27 membros da UE."""
    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)
    thread_id = f"test-graph-region-{uuid.uuid4()}"

    try:
        question = (
            "What is the 'access to electricity (% of population)' average for the European Union?"
        )
        result = await graph.ainvoke(_base_state(thread_id, question), config=_config(thread_id))

        assert result["query_plan"].country_scope == "region"
        assert result["query_plan"].region_code == "EU"
        assert result["query_plan"].countries == []
        assert result["population_data"] is not None
        assert result["population_data"].indicator_code == "EG.ELC.ACCS.ZS"
        assert result["raw_data"] is None
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.live_llm
@pytest.mark.asyncio
async def test_full_pipeline_all_scope_fetches_population_bundle(llm_cassette):
    """ "Quantos países" não nomeia país nenhum — Supervisor classifica
    country_scope="all", Structured Retrieval busca em lote para todos os
    países reais do World Bank (country=all)."""
    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)
    thread_id = f"test-graph-all-{uuid.uuid4()}"

    try:
        question = "How many countries have data for 'access to electricity (% of population)'?"
        result = await graph.ainvoke(_base_state(thread_id, question), config=_config(thread_id))

        assert result["query_plan"].country_scope == "all"
        assert result["query_plan"].countries == []
        assert result["population_data"] is not None
        assert result["population_data"].indicator_code == "EG.ELC.ACCS.ZS"
        assert len(result["population_data"].values) > 100  # população real do World Bank
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.live_llm
@pytest.mark.asyncio
async def test_full_pipeline_region_with_exclusion_resolves_via_existing_cascade(llm_cassette):
    """ "Excluindo Portugal" é resolvido pela MESMA cascata de país já
    usada para o âmbito nomeado (ADR 24) — aqui confiante, sem
    clarificação extra."""
    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)
    thread_id = f"test-graph-region-excl-{uuid.uuid4()}"

    try:
        question = (
            "What is the 'access to electricity (% of population)' average "
            "for the European Union, excluding Portugal?"
        )
        result = await graph.ainvoke(_base_state(thread_id, question), config=_config(thread_id))

        plan = result["query_plan"]
        assert plan.country_scope == "region"
        assert plan.region_code == "EU"
        assert len(plan.region_exclusions) == 1
        assert plan.region_exclusions[0].code == "PRT"
        assert result["awaiting_clarification"] is False
        assert result["population_data"] is not None
    finally:
        await checkpointer.adelete_thread(thread_id)


# --- ADR 28: indicator_scope="all" (sondagem por país, direção inversa do ADR 24) ---


@pytest.mark.integration
@pytest.mark.live_llm
@pytest.mark.asyncio
async def test_full_pipeline_indicator_scope_all_fetches_survey_bundle(llm_cassette):
    """Supervisor real (prompt v1.4.0) classifica "quantos indicadores"
    como indicator_scope="all" — Query Planning nunca resolve indicador
    nenhum (não há nenhum nomeado), Structured Retrieval sonda o catálogo
    inteiro em paralelo para Portugal."""
    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)
    thread_id = f"test-graph-indicator-all-{uuid.uuid4()}"

    try:
        question = "How many indicators are there data for in Portugal?"
        result = await graph.ainvoke(_base_state(thread_id, question), config=_config(thread_id))

        assert result["query_plan"].indicator_scope == "all"
        assert result["query_plan"].indicators == []
        assert result["query_plan"].countries[0].code == "PRT"
        assert result["indicator_survey"] is not None
        assert result["indicator_survey"].country_code == "PRT"
        assert len(result["indicator_survey"].values) > 50  # catálogo real (82 indicadores)
        assert result["raw_data"] is None
        assert result["population_data"] is None
    finally:
        await checkpointer.adelete_thread(thread_id)

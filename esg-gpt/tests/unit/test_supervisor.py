"""Unit tests for src/agents/supervisor.py (Fase 2.8, IMPLEMENTATION_PLAN.md).

Single-node agent (no interrupt()) — unlike Contextualizador/Query
Planning, there's no confidence threshold or clarification for the
Supervisor's own classification (§6.9 doesn't list one), so no separate
integration test is needed here. Live smoke tests against the real Groq
API (see docs/decisions.md ADR 14) already validated the classification
prompt itself across lookup/derived_analysis/interpretive/off_topic,
including the "different indicators can't be combined" boundary — these
mocked tests only verify supervisor.py's own plumbing (state updates),
not the LLM's judgment quality.
"""

from unittest.mock import AsyncMock, patch

import pytest

from src.agents import supervisor
from src.models.contracts import RewrittenQuestion, SupervisorDecision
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


def _loaded_prompt() -> LoadedPrompt:
    return LoadedPrompt(
        name="supervisor_classify", version="1.2.0", template="classify: {question}"
    )


async def _run_classified_as(mock_llm, question: str, question_type: str, reason: str) -> dict:
    decision = SupervisorDecision(question_type=question_type, reason=reason)
    mock_llm.set_response(decision)
    with patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())):
        return await supervisor.run(_base_state(question))


@pytest.mark.asyncio
async def test_run_classifies_lookup(mock_llm):
    result = await _run_classified_as(
        mock_llm, "CO2 de Portugal em 2021?", "lookup", "Pede um valor único."
    )

    assert result["question_type"] == "lookup"
    assert result["prompt_versions"] == {"supervisor": "supervisor_classify:1.2.0"}
    mock_llm.assert_awaited_once()
    _, kwargs = mock_llm.call_args
    assert kwargs["response_model"] is SupervisorDecision
    assert kwargs["prompt_version"] == "supervisor_classify:1.2.0"


@pytest.mark.asyncio
async def test_run_classifies_derived_analysis_across_years_same_country(mock_llm):
    result = await _run_classified_as(
        mock_llm,
        "Como evoluiu a pobreza no Brasil entre 2010 e 2021?",
        "derived_analysis",
        "Pede a evolução do mesmo indicador ao longo dos anos.",
    )

    assert result["question_type"] == "derived_analysis"


@pytest.mark.asyncio
async def test_run_classifies_derived_analysis_across_countries_same_indicator(mock_llm):
    """ADR 12/14 — derived_analysis também cobre cálculo do MESMO
    indicador entre vários países (média, ranking), não só entre anos."""
    result = await _run_classified_as(
        mock_llm,
        "Qual é a média de CO2 per capita entre Portugal, Brasil e Japão?",
        "derived_analysis",
        "Pede a média do mesmo indicador entre vários países.",
    )

    assert result["question_type"] == "derived_analysis"


@pytest.mark.asyncio
async def test_run_classifies_cross_indicator_comparison_as_lookup_not_derived(mock_llm):
    """O caso excluído (ADR 14, docs/decisions.md): comparar/combinar
    indicadores DIFERENTES nunca é derived_analysis (unidades e
    metodologias diferentes, não combináveis) — o prompt instrui o LLM a
    classificar isso como lookup (cada indicador reportado à parte), não
    como derived_analysis nem como off_topic. Este teste fixa o
    comportamento esperado da PLUMBING quando o LLM decide assim — a
    qualidade do próprio julgamento do LLM foi verificada ao vivo."""
    result = await _run_classified_as(
        mock_llm,
        "Compara as emissões de CO2 e a perda de floresta primária em Portugal.",
        "lookup",
        "Dois indicadores diferentes, cada um reportado à parte.",
    )

    assert result["question_type"] == "lookup"


@pytest.mark.asyncio
async def test_run_classifies_interpretive(mock_llm):
    result = await _run_classified_as(
        mock_llm,
        "Porque abrandou a desflorestação na Amazónia?",
        "interpretive",
        "Pede uma explicação qualitativa.",
    )

    assert result["question_type"] == "interpretive"


@pytest.mark.asyncio
async def test_run_classifies_off_topic(mock_llm):
    result = await _run_classified_as(
        mock_llm, "Dá-me uma receita de lasanha.", "off_topic", "Pede uma receita de cozinha."
    )

    assert result["question_type"] == "off_topic"


@pytest.mark.asyncio
async def test_run_propagates_indicator_scope_all(mock_llm):
    """ADR 28 — indicator_scope="all" (direção inversa do ADR 24) tem de
    chegar ao state tal como country_scope já chega, para Query Planning
    saber saltar a resolução de indicador."""
    decision = SupervisorDecision(
        question_type="derived_analysis",
        indicator_scope="all",
        reason="Pergunta pelo catálogo inteiro, sem indicador nomeado.",
    )
    mock_llm.set_response(decision)
    with patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())):
        result = await supervisor.run(_base_state("Quantos indicadores há para Portugal?"))

    assert result["indicator_scope"] == "all"
    assert result["country_scope"] == "named"


@pytest.mark.asyncio
async def test_run_propagates_indicator_scope_none(mock_llm):
    """ADR 36 — "que países há na UE" não nomeia indicador nenhum."""
    decision = SupervisorDecision(
        question_type="lookup",
        indicator_scope="none",
        country_scope="region",
        region_code="EU",
        reason="Pergunta pelos membros do grupo, sem indicador nomeado.",
    )
    mock_llm.set_response(decision)
    with patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())):
        result = await supervisor.run(_base_state("What countries are in the EU?"))

    assert result["indicator_scope"] == "none"
    assert result["country_scope"] == "region"
    assert result["region_code"] == "EU"


@pytest.mark.asyncio
async def test_run_flags_no_answer_for_indicator_scope_all_without_named_country(mock_llm):
    """Fix às guardas do ADR 28/36: `_route_after_supervisor` (graph.py)
    já reconhece indicator_scope="all"+country_scope!="named" como sem
    resposta razoável e termina em END, mas routing não muda estado —
    sem isto, fallback_level ficava em "none" e o utilizador via silêncio
    total (confirmado ao vivo, "Rank all countries by ESG performance")."""
    decision = SupervisorDecision(
        question_type="lookup",
        indicator_scope="all",
        country_scope="all",
        reason="Pede o catálogo inteiro para todos os países.",
    )
    mock_llm.set_response(decision)
    with patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())):
        result = await supervisor.run(_base_state("Rank all countries by ESG performance."))

    assert result["fallback_level"] == "no_answer"


@pytest.mark.asyncio
async def test_run_flags_no_answer_for_indicator_scope_none_without_region(mock_llm):
    """ADR 36 — indicator_scope="none" só faz sentido com country_scope=
    "region"; qualquer outra combinação é o mesmo tipo de beco sem saída."""
    decision = SupervisorDecision(
        question_type="lookup",
        indicator_scope="none",
        country_scope="named",
        reason="Pergunta sobre composição de grupo, mas sem grupo nomeado.",
    )
    mock_llm.set_response(decision)
    with patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())):
        result = await supervisor.run(_base_state("pergunta mal formada"))

    assert result["fallback_level"] == "no_answer"


@pytest.mark.asyncio
async def test_run_does_not_flag_no_answer_for_valid_indicator_scope_all(mock_llm):
    """Não dispara para a combinação VÁLIDA (ADR 28: indicator_scope="all"
    exige country_scope="named", exatamente o que já é testado em
    test_run_propagates_indicator_scope_all) — só a combinação inválida."""
    decision = SupervisorDecision(
        question_type="derived_analysis",
        indicator_scope="all",
        country_scope="named",
        reason="Pergunta pelo catálogo inteiro de Portugal.",
    )
    mock_llm.set_response(decision)
    with patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())):
        result = await supervisor.run(_base_state("Quantos indicadores há para Portugal?"))

    assert result["fallback_level"] == "none"


@pytest.mark.asyncio
async def test_run_does_not_flag_no_answer_for_off_topic_with_dead_end_scopes(mock_llm):
    """A guarda só se aplica a lookup/derived_analysis — off_topic (e as
    outras categorias) já terminam em END por um motivo diferente, que
    não é "sem resposta razoável" e não deve ser marcado como tal, mesmo
    que os scopes (defaults não usados nesta categoria) coincidam."""
    decision = SupervisorDecision(
        question_type="off_topic",
        indicator_scope="none",
        country_scope="all",
        reason="Não é sobre ESG.",
    )
    mock_llm.set_response(decision)
    with patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())):
        result = await supervisor.run(_base_state("dá-me uma receita de lasanha"))

    assert result["fallback_level"] == "none"


@pytest.mark.asyncio
async def test_run_accumulates_token_usage_across_calls(mock_llm):
    decision = SupervisorDecision(question_type="lookup", reason="x")
    mock_llm.set_response(
        decision, token_usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    )
    state = _base_state("q", token_usage={"supervisor": 100, "contextualizer": 50})

    with patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())):
        result = await supervisor.run(state)

    assert result["token_usage"] == {"supervisor": 115, "contextualizer": 50}

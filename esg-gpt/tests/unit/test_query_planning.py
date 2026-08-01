"""Unit tests for src/agents/query_planning.py (Fase 2.5-2.7,
IMPLEMENTATION_PLAN.md).

Only `run()` is covered here — `clarify()` calls interrupt(), which needs
a real compiled graph + checkpointer to mean anything; that round trip
(single, chained, and multi-entity clarification) is covered in
tests/integration/test_query_planning.py, mirroring the split already
used for src/agents/contextualizer.py.

Patches src.tools.resolution/embeddings/qdrant at their source (module-
qualified access, same convention as tests/fixtures/llm_mock.py) — no
real Postgres/Qdrant/Azure Foundry needed for this suite. Mocks return
MENTIONS (list[list[ScoredMatch]]) — ADR 12, mudança de âmbito para
suportar múltiplas entidades por pergunta.
"""

from unittest.mock import AsyncMock, patch

import pytest

from src.agents import query_planning
from src.agents.clarification import NONE_OF_THESE_VALUE
from src.models.contracts import ResolvedEntity, RewrittenQuestion
from src.tools.resolution import ScoredMatch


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


@pytest.mark.asyncio
async def test_run_resolves_single_entity_confidently_via_exact():
    indicator_mentions = [
        [ScoredMatch(code="EN.ATM.CO2E.PC", name="CO2 emissions", score=1.0, method="exact")]
    ]
    country_mentions = [[ScoredMatch(code="PRT", name="Portugal", score=1.0, method="exact")]]

    with (
        patch(
            "src.tools.resolution.resolve_indicator_mentions",
            AsyncMock(return_value=indicator_mentions),
        ),
        patch("src.tools.resolution.resolve_country_mentions", return_value=country_mentions),
        patch("src.tools.embeddings.embed", AsyncMock()) as mock_embed,
    ):
        result = await query_planning.run(_base_state("CO2 emissions Portugal"))

    mock_embed.assert_not_awaited()  # não precisou do fallback semântico
    assert result["query_plan"].indicators == [
        ResolvedEntity(code="EN.ATM.CO2E.PC", resolution_method="exact", score=1.0, margin=1.0)
    ]
    assert result["query_plan"].countries == [
        ResolvedEntity(code="PRT", resolution_method="exact", score=1.0, margin=1.0)
    ]
    assert result["awaiting_clarification"] is False
    assert result["compatibility_check"].compatible is True


@pytest.mark.asyncio
async def test_run_falls_back_to_semantic_for_single_ambiguous_mention():
    ambiguous_fuzzy = [
        [
            ScoredMatch(code="A.1", name="Something", score=0.3, method="fuzzy"),
            ScoredMatch(code="A.2", name="Other", score=0.29, method="fuzzy"),
        ]
    ]
    country_mentions = [[ScoredMatch(code="PRT", name="Portugal", score=1.0, method="exact")]]

    with (
        patch(
            "src.tools.resolution.resolve_indicator_mentions",
            AsyncMock(return_value=ambiguous_fuzzy),
        ),
        patch("src.tools.resolution.resolve_country_mentions", return_value=country_mentions),
        patch("src.tools.embeddings.embed", AsyncMock(return_value=[[0.1, 0.2]])),
        patch(
            "src.tools.qdrant.search_indicators",
            AsyncMock(
                return_value=[
                    ("EN.ATM.CO2E.PC", "CO2 emissions", 0.7),
                    ("EN.GHG.CO2.MT.CE.AR5", "Total CO2", 0.3),
                ]
            ),
        ),
    ):
        result = await query_planning.run(_base_state("quanto CO2 emite Portugal"))

    assert result["query_plan"].indicators[0].code == "EN.ATM.CO2E.PC"
    assert result["query_plan"].indicators[0].resolution_method == "semantic"
    assert result["awaiting_clarification"] is False


@pytest.mark.asyncio
async def test_run_offers_indicator_clarification_when_still_not_confident():
    ambiguous_fuzzy = [[ScoredMatch(code="A.1", name="Something", score=0.3, method="fuzzy")]]
    ambiguous_semantic = [
        ("A.1", "Something", 0.4),
        ("A.2", "Other", 0.38),
    ]

    with (
        patch(
            "src.tools.resolution.resolve_indicator_mentions",
            AsyncMock(return_value=ambiguous_fuzzy),
        ),
        patch("src.tools.embeddings.embed", AsyncMock(return_value=[[0.1, 0.2]])),
        patch("src.tools.qdrant.search_indicators", AsyncMock(return_value=ambiguous_semantic)),
        patch("src.tools.resolution.resolve_country_mentions") as mock_country,
        patch("src.tools.resolution.short_descriptions_for", AsyncMock(return_value={})),
    ):
        result = await query_planning.run(_base_state("pergunta vaga"))

    mock_country.assert_not_called()  # país nem chega a ser resolvido
    assert result["query_plan"] is None
    assert result["awaiting_clarification"] is True
    assert result["clarification"].type == "indicator_ambiguous"
    options = {opt.value for opt in result["clarification"].options}
    assert options == {"A.1", "A.2", NONE_OF_THESE_VALUE}


@pytest.mark.asyncio
async def test_run_flags_clarification_as_low_confidence_when_semantic_top1_is_below_the_floor():
    """ADR 43, Correção 2 — caso confirmado ao vivo: "GDP per capita" não
    existe no catálogo (só "GDP growth"), e o top-1 semântico da FRASE
    completa caía a 0.454-0.478, quase indistinguível do score de uma
    frase code-switched sobre um indicador REAL ("GDP growth", 0.478) —
    nenhum piso escalar separa os dois casos com segurança, por isso a
    Correção 2 NUNCA recusa oferecer as opções (revertido depois de
    confirmar ao vivo que recusaria um indicador genuíno). Continua a
    oferecer clarificação normal, só marcada como low_confidence=True."""
    ambiguous_fuzzy = [[ScoredMatch(code="A.1", name="Something", score=0.3, method="fuzzy")]]
    ambiguous_semantic = [
        ("A.1", "Something", 0.45),
        ("A.2", "Other", 0.4),
    ]

    with (
        patch(
            "src.tools.resolution.resolve_indicator_mentions",
            AsyncMock(return_value=ambiguous_fuzzy),
        ),
        patch("src.tools.embeddings.embed", AsyncMock(return_value=[[0.1, 0.2]])),
        patch("src.tools.qdrant.search_indicators", AsyncMock(return_value=ambiguous_semantic)),
        patch("src.tools.resolution.resolve_country_mentions") as mock_country,
        patch("src.tools.resolution.short_descriptions_for", AsyncMock(return_value={})),
    ):
        result = await query_planning.run(_base_state("pergunta vaga"))

    mock_country.assert_not_called()
    assert result["awaiting_clarification"] is True
    assert result["clarification"].low_confidence is True
    options = {opt.value for opt in result["clarification"].options}
    assert options == {"A.1", "A.2", NONE_OF_THESE_VALUE}


@pytest.mark.asyncio
async def test_run_does_not_call_embeddings_api_on_empty_question():
    """Regressão (teste manual, ADR 10): a API de embeddings da Azure
    Foundry rejeita string vazia com 400 Bad Request. Não há nada para
    embutir mesmo — skip do fallback semântico, cai para clarificação via
    fuzzy (não confiante) sem crash."""
    ambiguous_fuzzy = [[ScoredMatch(code="A.1", name="Something", score=0.1, method="fuzzy")]]

    with (
        patch(
            "src.tools.resolution.resolve_indicator_mentions",
            AsyncMock(return_value=ambiguous_fuzzy),
        ),
        patch("src.tools.embeddings.embed", AsyncMock()) as mock_embed,
        patch("src.tools.resolution.short_descriptions_for", AsyncMock(return_value={})),
    ):
        result = await query_planning.run(_base_state(""))

    mock_embed.assert_not_awaited()
    assert result["awaiting_clarification"] is True


@pytest.mark.asyncio
async def test_run_indicator_clarification_includes_short_descriptions():
    """ADR 32 — resolve o problema de nomes de indicador parecidos
    demais para distinguir só pelo label; description vem de
    resolution.short_descriptions_for, pedida só para indicator_
    ambiguous (nunca para country_ambiguous, sem fonte equivalente)."""
    ambiguous_fuzzy = [
        [
            ScoredMatch(code="EN.GHG.CO2.MT.CE.AR5", name="Total CO2", score=0.5, method="fuzzy"),
            ScoredMatch(
                code="EN.GHG.CO2.PC.CE.AR5", name="CO2 per capita", score=0.5, method="fuzzy"
            ),
        ]
    ]
    descriptions = {
        "EN.GHG.CO2.MT.CE.AR5": "Total emissions in megatons.",
        "EN.GHG.CO2.PC.CE.AR5": "Emissions per person.",
    }

    ambiguous_semantic = [
        ("EN.GHG.CO2.MT.CE.AR5", "Total CO2", 0.4),
        ("EN.GHG.CO2.PC.CE.AR5", "CO2 per capita", 0.38),
    ]

    with (
        patch(
            "src.tools.resolution.resolve_indicator_mentions",
            AsyncMock(return_value=ambiguous_fuzzy),
        ),
        patch("src.tools.embeddings.embed", AsyncMock(return_value=[[0.1, 0.2]])),
        patch("src.tools.qdrant.search_indicators", AsyncMock(return_value=ambiguous_semantic)),
        patch("src.tools.resolution.short_descriptions_for", AsyncMock(return_value=descriptions)),
    ):
        result = await query_planning.run(_base_state("emissões de CO2"))

    options = {opt.value: opt.description for opt in result["clarification"].options}
    assert options == {**descriptions, NONE_OF_THESE_VALUE: None}


@pytest.mark.asyncio
async def test_run_offers_country_clarification_when_indicator_confident_but_country_not():
    indicator_mentions = [
        [ScoredMatch(code="EN.ATM.CO2E.PC", name="CO2 emissions", score=1.0, method="exact")]
    ]
    ambiguous_country = [
        [
            ScoredMatch(code="COD", name="Congo, Dem. Rep.", score=1.0, method="fuzzy"),
            ScoredMatch(code="COG", name="Congo, Rep.", score=1.0, method="fuzzy"),
        ]
    ]

    with (
        patch(
            "src.tools.resolution.resolve_indicator_mentions",
            AsyncMock(return_value=indicator_mentions),
        ),
        patch("src.tools.resolution.resolve_country_mentions", return_value=ambiguous_country),
    ):
        result = await query_planning.run(_base_state("CO2 do Congo"))

    assert result["query_plan"] is None
    assert result["awaiting_clarification"] is True
    assert result["clarification"].type == "country_ambiguous"
    options = {opt.value for opt in result["clarification"].options}
    assert options == {"COD", "COG", NONE_OF_THESE_VALUE}


# --- ADR 28: indicator_scope="all" (direção inversa do ADR 24) ---


@pytest.mark.asyncio
async def test_run_with_indicator_scope_all_skips_indicator_resolution():
    country_mentions = [[ScoredMatch(code="PRT", name="Portugal", score=1.0, method="exact")]]

    with (
        patch("src.tools.resolution.resolve_indicator_mentions") as mock_indicator,
        patch("src.tools.resolution.resolve_country_mentions", return_value=country_mentions),
    ):
        result = await query_planning.run(
            _base_state("Quantos indicadores há para Portugal?", indicator_scope="all")
        )

    mock_indicator.assert_not_called()  # sem indicador nomeado, nada a resolver
    assert result["awaiting_clarification"] is False
    plan = result["query_plan"]
    assert plan.indicator_scope == "all"
    assert plan.indicators == []
    assert plan.countries == [
        ResolvedEntity(code="PRT", resolution_method="exact", score=1.0, margin=1.0)
    ]


# --- ADR 12: múltiplas entidades por pergunta ---


@pytest.mark.asyncio
async def test_run_resolves_two_confident_country_mentions_without_clarification():
    indicator_mentions = [
        [ScoredMatch(code="EN.ATM.CO2E.PC", name="CO2 emissions", score=1.0, method="exact")]
    ]
    country_mentions = [
        [ScoredMatch(code="BRA", name="Brazil", score=1.0, method="exact")],
        [ScoredMatch(code="IND", name="India", score=1.0, method="exact")],
    ]

    with (
        patch(
            "src.tools.resolution.resolve_indicator_mentions",
            AsyncMock(return_value=indicator_mentions),
        ),
        patch("src.tools.resolution.resolve_country_mentions", return_value=country_mentions),
    ):
        result = await query_planning.run(_base_state("Compara o Brasil e a Índia"))

    assert result["awaiting_clarification"] is False
    assert {e.code for e in result["query_plan"].countries} == {"BRA", "IND"}


@pytest.mark.asyncio
async def test_run_offers_clarification_for_the_ambiguous_mention_among_several():
    """Duas menções de país: a 1ª (Brasil) já é confiante, a 2ª (Congo)
    não é — run() deve parar exatamente nesta, não na primeira."""
    indicator_mentions = [
        [ScoredMatch(code="EN.ATM.CO2E.PC", name="CO2 emissions", score=1.0, method="exact")]
    ]
    country_mentions = [
        [ScoredMatch(code="BRA", name="Brazil", score=1.0, method="exact")],
        [
            ScoredMatch(code="COD", name="Congo, Dem. Rep.", score=1.0, method="fuzzy"),
            ScoredMatch(code="COG", name="Congo, Rep.", score=1.0, method="fuzzy"),
        ],
    ]

    with (
        patch(
            "src.tools.resolution.resolve_indicator_mentions",
            AsyncMock(return_value=indicator_mentions),
        ),
        patch("src.tools.resolution.resolve_country_mentions", return_value=country_mentions),
    ):
        result = await query_planning.run(_base_state("Brasil e Congo"))

    assert result["awaiting_clarification"] is True
    options = {opt.value for opt in result["clarification"].options}
    assert options == {"COD", "COG", NONE_OF_THESE_VALUE}


@pytest.mark.asyncio
async def test_run_resolves_two_confident_indicator_mentions_without_clarification():
    indicator_mentions = [
        [ScoredMatch(code="SP.DYN.LE00.IN", name="Life expectancy", score=1.0, method="exact")],
        [ScoredMatch(code="SI.POV.GINI", name="Gini index", score=1.0, method="exact")],
    ]
    country_mentions = [[ScoredMatch(code="BRA", name="Brazil", score=1.0, method="exact")]]

    with (
        patch(
            "src.tools.resolution.resolve_indicator_mentions",
            AsyncMock(return_value=indicator_mentions),
        ),
        patch("src.tools.resolution.resolve_country_mentions", return_value=country_mentions),
        patch("src.tools.embeddings.embed", AsyncMock()) as mock_embed,
    ):
        result = await query_planning.run(_base_state("SP.DYN.LE00.IN e SI.POV.GINI no Brasil"))

    mock_embed.assert_not_awaited()  # múltiplas menções literais -> nunca tenta semântico
    assert result["awaiting_clarification"] is False
    assert {e.code for e in result["query_plan"].indicators} == {"SP.DYN.LE00.IN", "SI.POV.GINI"}


# --- ADR 24: âmbito populacional (country_scope="all"/"region") ---


@pytest.mark.asyncio
async def test_run_with_country_scope_all_skips_country_resolution():
    indicator_mentions = [
        [ScoredMatch(code="EN.ATM.CO2E.PC", name="CO2 emissions", score=1.0, method="exact")]
    ]

    with (
        patch(
            "src.tools.resolution.resolve_indicator_mentions",
            AsyncMock(return_value=indicator_mentions),
        ),
        patch("src.tools.resolution.resolve_country_mentions") as mock_country,
    ):
        result = await query_planning.run(
            _base_state("Quantos países têm dados de CO2?", country_scope="all")
        )

    mock_country.assert_not_called()  # sem país nomeado, nada a resolver
    assert result["awaiting_clarification"] is False
    assert result["query_plan"].country_scope == "all"
    assert result["query_plan"].countries == []


@pytest.mark.asyncio
async def test_run_with_country_scope_region_no_exclusion():
    indicator_mentions = [
        [ScoredMatch(code="EN.ATM.CO2E.PC", name="CO2 emissions", score=1.0, method="exact")]
    ]

    with (
        patch(
            "src.tools.resolution.resolve_indicator_mentions",
            AsyncMock(return_value=indicator_mentions),
        ),
        patch("src.tools.resolution.resolve_country_mentions") as mock_country,
    ):
        result = await query_planning.run(
            _base_state("Qual a média da UE para CO2?", country_scope="region", region_code="EU")
        )

    mock_country.assert_not_called()
    plan = result["query_plan"]
    assert plan.country_scope == "region"
    assert plan.region_code == "EU"
    assert plan.region_exclusions == []


@pytest.mark.asyncio
async def test_run_with_region_exclusion_resolves_it_via_existing_cascade():
    indicator_mentions = [
        [ScoredMatch(code="EN.ATM.CO2E.PC", name="CO2 emissions", score=1.0, method="exact")]
    ]
    exclusion_match = [[ScoredMatch(code="ESP", name="Spain", score=1.0, method="exact")]]

    with (
        patch(
            "src.tools.resolution.resolve_indicator_mentions",
            AsyncMock(return_value=indicator_mentions),
        ),
        patch(
            "src.tools.resolution.resolve_country_mentions", return_value=exclusion_match
        ) as mock_country,
    ):
        result = await query_planning.run(
            _base_state(
                "Qual a média da UE para CO2, excluindo a Espanha?",
                country_scope="region",
                region_code="EU",
                region_exclusion_hint="Espanha",
            )
        )

    mock_country.assert_called_once_with("Espanha", top_k=query_planning.TOP_K)
    plan = result["query_plan"]
    assert plan.region_exclusions == [
        ResolvedEntity(code="ESP", resolution_method="exact", score=1.0, margin=1.0)
    ]


@pytest.mark.asyncio
async def test_run_with_invalid_region_code_triggers_clarification():
    """ADR 29 — defesa em profundidade: se o Supervisor alguma vez
    devolver um region_code fora da lista real (nunca observado ao vivo,
    mas sem garantia estrutural), run() nunca deixa isto chegar a
    regions.get_region_members (que faria KeyError não tratado) — trata
    como clarificação, mesma rede de segurança do resto do agente."""
    indicator_mentions = [
        [ScoredMatch(code="EN.ATM.CO2E.PC", name="CO2 emissions", score=1.0, method="exact")]
    ]

    with patch(
        "src.tools.resolution.resolve_indicator_mentions",
        AsyncMock(return_value=indicator_mentions),
    ):
        result = await query_planning.run(
            _base_state(
                "Qual a média de CO2 para a Eropa?",
                country_scope="region",
                region_code="NOT_A_REAL_REGION",
            )
        )

    assert result["query_plan"] is None
    assert result["awaiting_clarification"] is True
    assert result["clarification"].type == "country_ambiguous"
    offered = {opt.value for opt in result["clarification"].options}
    assert "EU" in offered  # lista real de regiões, não um placeholder


@pytest.mark.asyncio
async def test_run_with_ambiguous_region_exclusion_triggers_clarification():
    indicator_mentions = [
        [ScoredMatch(code="EN.ATM.CO2E.PC", name="CO2 emissions", score=1.0, method="exact")]
    ]
    ambiguous_exclusion = [
        [
            ScoredMatch(code="COD", name="Congo, Dem. Rep.", score=1.0, method="fuzzy"),
            ScoredMatch(code="COG", name="Congo, Rep.", score=1.0, method="fuzzy"),
        ]
    ]

    with (
        patch(
            "src.tools.resolution.resolve_indicator_mentions",
            AsyncMock(return_value=indicator_mentions),
        ),
        patch("src.tools.resolution.resolve_country_mentions", return_value=ambiguous_exclusion),
    ):
        result = await query_planning.run(
            _base_state(
                "Qual a média da UE para CO2, excluindo o Congo?",
                country_scope="region",
                region_code="EU",
                region_exclusion_hint="Congo",
            )
        )

    assert result["query_plan"] is None
    assert result["awaiting_clarification"] is True
    assert result["clarification"].type == "country_ambiguous"
    options = {opt.value for opt in result["clarification"].options}
    assert options == {"COD", "COG", NONE_OF_THESE_VALUE}

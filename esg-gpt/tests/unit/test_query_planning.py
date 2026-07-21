"""Unit tests for src/agents/query_planning.py (Fase 2.5-2.7,
IMPLEMENTATION_PLAN.md).

Only `run()` is covered here — `clarify()` calls interrupt(), which needs
a real compiled graph + checkpointer to mean anything; that round trip
(single and chained double clarification) is covered in
tests/integration/test_query_planning.py, mirroring the split already
used for src/agents/contextualizer.py.

Patches src.tools.resolution/embeddings/qdrant at their source (module-
qualified access, same convention as tests/fixtures/llm_mock.py) — no
real Postgres/Qdrant/Azure Foundry needed for this suite.
"""

from unittest.mock import AsyncMock, patch

import pytest

from src.agents import query_planning
from src.models.contracts import RewrittenQuestion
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
    state.update(overrides)
    return state


@pytest.mark.asyncio
async def test_run_resolves_confidently_via_fuzzy_only():
    indicator_matches = [
        ScoredMatch(code="EN.ATM.CO2E.PC", name="CO2 emissions", score=1.0, method="exact")
    ]
    country_matches = [ScoredMatch(code="PRT", name="Portugal", score=1.0, method="exact")]

    with (
        patch("src.tools.resolution.resolve_indicator", AsyncMock(return_value=indicator_matches)),
        patch("src.tools.resolution.resolve_country", return_value=country_matches),
        patch("src.tools.embeddings.embed", AsyncMock()) as mock_embed,
    ):
        result = await query_planning.run(_base_state("CO2 emissions Portugal"))

    mock_embed.assert_not_awaited()  # não precisou do fallback semântico
    assert result["query_plan"].indicator_code == "EN.ATM.CO2E.PC"
    assert result["query_plan"].country_code == "PRT"
    assert result["query_plan"].resolution_method == "exact"
    assert result["awaiting_clarification"] is False
    assert result["compatibility_check"].compatible is True


@pytest.mark.asyncio
async def test_run_falls_back_to_semantic_when_fuzzy_not_confident():
    ambiguous_fuzzy = [
        ScoredMatch(code="A.1", name="Something", score=0.3, method="fuzzy"),
        ScoredMatch(code="A.2", name="Other", score=0.29, method="fuzzy"),
    ]
    country_matches = [ScoredMatch(code="PRT", name="Portugal", score=1.0, method="exact")]

    with (
        patch("src.tools.resolution.resolve_indicator", AsyncMock(return_value=ambiguous_fuzzy)),
        patch("src.tools.resolution.resolve_country", return_value=country_matches),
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

    assert result["query_plan"].indicator_code == "EN.ATM.CO2E.PC"
    assert result["query_plan"].resolution_method == "semantic"
    assert result["awaiting_clarification"] is False


@pytest.mark.asyncio
async def test_run_offers_indicator_clarification_when_still_not_confident():
    ambiguous_fuzzy = [ScoredMatch(code="A.1", name="Something", score=0.3, method="fuzzy")]
    ambiguous_semantic = [
        ("A.1", "Something", 0.4),
        ("A.2", "Other", 0.38),
    ]

    with (
        patch("src.tools.resolution.resolve_indicator", AsyncMock(return_value=ambiguous_fuzzy)),
        patch("src.tools.embeddings.embed", AsyncMock(return_value=[[0.1, 0.2]])),
        patch("src.tools.qdrant.search_indicators", AsyncMock(return_value=ambiguous_semantic)),
        patch("src.tools.resolution.resolve_country") as mock_country,
    ):
        result = await query_planning.run(_base_state("pergunta vaga"))

    mock_country.assert_not_called()  # país nem chega a ser resolvido
    assert result["query_plan"] is None
    assert result["awaiting_clarification"] is True
    assert result["clarification"].type == "indicator_ambiguous"
    assert {opt.value for opt in result["clarification"].options} == {"A.1", "A.2"}


@pytest.mark.asyncio
async def test_run_does_not_call_embeddings_api_on_empty_question():
    """Regressão (teste manual, ADR 10): a API de embeddings da Azure
    Foundry rejeita string vazia com 400 Bad Request. Não há nada para
    embutir mesmo — skip do fallback semântico, cai para clarificação via
    fuzzy (não confiante) sem crash."""
    ambiguous_fuzzy = [ScoredMatch(code="A.1", name="Something", score=0.1, method="fuzzy")]

    with (
        patch("src.tools.resolution.resolve_indicator", AsyncMock(return_value=ambiguous_fuzzy)),
        patch("src.tools.embeddings.embed", AsyncMock()) as mock_embed,
    ):
        result = await query_planning.run(_base_state(""))

    mock_embed.assert_not_awaited()
    assert result["awaiting_clarification"] is True


@pytest.mark.asyncio
async def test_run_offers_country_clarification_when_indicator_confident_but_country_not():
    indicator_matches = [
        ScoredMatch(code="EN.ATM.CO2E.PC", name="CO2 emissions", score=1.0, method="exact")
    ]
    ambiguous_country = [
        ScoredMatch(code="COD", name="Congo, Dem. Rep.", score=1.0, method="fuzzy"),
        ScoredMatch(code="COG", name="Congo, Rep.", score=1.0, method="fuzzy"),
    ]

    with (
        patch("src.tools.resolution.resolve_indicator", AsyncMock(return_value=indicator_matches)),
        patch("src.tools.resolution.resolve_country", return_value=ambiguous_country),
    ):
        result = await query_planning.run(_base_state("CO2 do Congo"))

    assert result["query_plan"] is None
    assert result["awaiting_clarification"] is True
    assert result["clarification"].type == "country_ambiguous"
    assert {opt.value for opt in result["clarification"].options} == {"COD", "COG"}

"""Recuperação sobre o corpus (Fase 4.2).

`hybrid` é a ÚNICA variável entre a baseline e a condição C2 da ablação de
H3 (proposta §7.1) — o que estes testes fixam é que as duas condições saem
do mesmo caminho de código, porque um fork tornaria a comparação uma
comparação entre implementações e não entre técnicas.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from qdrant_client.models import Fusion

from src.tools import qdrant


def _ponto(chunk_id: str, score: float, **payload) -> SimpleNamespace:
    return SimpleNamespace(
        id=chunk_id, score=score, payload={"chunk_id": chunk_id, "text": "t", **payload}
    )


def _cliente(pontos):
    cliente = AsyncMock()
    cliente.query_points = AsyncMock(return_value=SimpleNamespace(points=pontos))
    return cliente


@pytest.mark.asyncio
async def test_the_baseline_runs_the_dense_vector_alone():
    cliente = _cliente([_ponto("c1", 0.6)])
    with (
        patch.object(qdrant, "get_client", return_value=cliente),
        patch("src.tools.embeddings.embed", AsyncMock(return_value=[[0.1] * 1536])),
    ):
        await qdrant.search_corpus("q", hybrid=False)

    kwargs = cliente.query_points.call_args.kwargs
    assert kwargs["using"] == qdrant.DENSE_VECTOR
    assert "prefetch" not in kwargs


@pytest.mark.asyncio
async def test_the_hybrid_condition_fuses_both_branches_server_side():
    """RRF do lado do SERVIDOR: as pontuações dos dois ramos não são
    comparáveis (cosseno entre -1 e 1, BM25 sem limite), por isso a fusão é
    por posição e não por soma."""
    cliente = _cliente([_ponto("c1", 0.8)])
    with (
        patch.object(qdrant, "get_client", return_value=cliente),
        patch("src.tools.embeddings.embed", AsyncMock(return_value=[[0.1] * 1536])),
        patch(
            "src.ingestion.pipeline.sparse_vectors",
            return_value=[{"indices": [1, 2], "values": [0.5, 0.5]}],
        ),
    ):
        await qdrant.search_corpus("q", hybrid=True)

    kwargs = cliente.query_points.call_args.kwargs
    assert kwargs["query"].fusion == Fusion.RRF
    ramos = {p.using for p in kwargs["prefetch"]}
    assert ramos == {qdrant.DENSE_VECTOR, qdrant.SPARSE_VECTOR}


@pytest.mark.asyncio
async def test_each_branch_prefetches_more_than_the_final_top_k():
    """O RRF funde por posição: um excerto que só aparece no ramo esparso
    tem de estar no seu prefetch para poder subir na fusão."""
    cliente = _cliente([])
    with (
        patch.object(qdrant, "get_client", return_value=cliente),
        patch("src.tools.embeddings.embed", AsyncMock(return_value=[[0.1] * 1536])),
        patch(
            "src.ingestion.pipeline.sparse_vectors",
            return_value=[{"indices": [1], "values": [1.0]}],
        ),
    ):
        await qdrant.search_corpus("q", top_k=5, hybrid=True)

    kwargs = cliente.query_points.call_args.kwargs
    assert kwargs["limit"] == 5
    assert all(p.limit > 5 for p in kwargs["prefetch"])


@pytest.mark.asyncio
async def test_the_country_filter_reaches_both_branches():
    """Filtrar só um dos ramos deixaria o outro trazer documentos de países
    que o utilizador excluiu, e a fusão misturaria os dois."""
    cliente = _cliente([])
    with (
        patch.object(qdrant, "get_client", return_value=cliente),
        patch("src.tools.embeddings.embed", AsyncMock(return_value=[[0.1] * 1536])),
        patch(
            "src.ingestion.pipeline.sparse_vectors",
            return_value=[{"indices": [1], "values": [1.0]}],
        ),
    ):
        await qdrant.search_corpus("q", hybrid=True, countries=["BRA"])

    prefetch = cliente.query_points.call_args.kwargs["prefetch"]
    assert all(p.filter is not None for p in prefetch)
    assert all(p.filter.must[0].key == "countries" for p in prefetch)


@pytest.mark.asyncio
async def test_the_stage_one_score_travels_with_the_chunk():
    """A §7.1 reporta Recall@10 sobre esta pontuação e Recall@3/MRR sobre a
    do reranker — perdê-la aqui tornaria as duas fases inseparáveis."""
    cliente = _cliente([_ponto("c1", 0.42, source_file="a.pdf")])
    with (
        patch.object(qdrant, "get_client", return_value=cliente),
        patch("src.tools.embeddings.embed", AsyncMock(return_value=[[0.1] * 1536])),
    ):
        [chunk] = await qdrant.search_corpus("q", hybrid=False)

    assert chunk["score"] == 0.42
    assert chunk["chunk_id"] == "c1"
    assert chunk["source_file"] == "a.pdf"

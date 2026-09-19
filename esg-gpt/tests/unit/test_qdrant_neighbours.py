"""Expansão de vizinhos: a fronteira de secção pertence ao índice.

O risco que estes testes fecham é o de trazer o parágrafo errado, de outro
documento ou de outra secção, com a mesma aparência de legitimidade — o modo
de falha que no eixo numérico é impossível por construção, e que no eixo de
grounding não tem verificador a apanhá-lo (ADR 122).
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from src.tools import qdrant


def _ponto(source: str, parent: str, pos: int) -> SimpleNamespace:
    return SimpleNamespace(
        payload={
            "source_file": source,
            "parent_id": parent,
            "section_position": pos,
            "text": f"t{pos}",
        }
    )


def _cliente(pontos: list[SimpleNamespace]) -> AsyncMock:
    cliente = AsyncMock()
    cliente.scroll = AsyncMock(return_value=(pontos, None))
    return cliente


@pytest.mark.asyncio
async def test_the_filter_pins_both_the_document_and_the_section():
    cliente = _cliente([])
    with patch.object(qdrant, "get_client", return_value=cliente):
        await qdrant.fetch_section_neighbours(
            "c", {"source_file": "a.pdf", "parent_id": "s1", "section_position": 1}
        )

    condicoes = cliente.scroll.call_args.kwargs["scroll_filter"].must
    assert {c.key for c in condicoes} == {"source_file", "parent_id"}
    assert {c.match.value for c in condicoes} == {"a.pdf", "s1"}


@pytest.mark.asyncio
async def test_the_chunk_itself_is_not_returned_as_its_own_neighbour():
    pontos = [_ponto("a.pdf", "s1", i) for i in range(3)]
    with patch.object(qdrant, "get_client", return_value=_cliente(pontos)):
        vizinhos = await qdrant.fetch_section_neighbours(
            "c", {"source_file": "a.pdf", "parent_id": "s1", "section_position": 1}
        )

    assert [v["section_position"] for v in vizinhos] == [0, 2]


@pytest.mark.asyncio
async def test_the_window_bounds_how_far_the_expansion_reaches():
    pontos = [_ponto("a.pdf", "s1", i) for i in range(6)]
    with patch.object(qdrant, "get_client", return_value=_cliente(pontos)):
        vizinhos = await qdrant.fetch_section_neighbours(
            "c", {"source_file": "a.pdf", "parent_id": "s1", "section_position": 3}, janela=2
        )

    assert [v["section_position"] for v in vizinhos] == [1, 2, 4, 5]

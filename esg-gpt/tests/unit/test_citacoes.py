"""Citação por frase dos excertos e marca † (ADR 372), sem LLM."""

from unittest.mock import patch

from src.agents import orchestrator, report, tools_registry


def _chunk(cid: str, titulo: str, seccao: str, withheld: bool = False) -> dict:
    return {
        "chunk_id": cid,
        "text": "…",
        "metadata": {"title": titulo, "publication_date": "2023-01-01", "section_title": seccao},
        **({"withheld": True} if withheld else {}),
    }


_CHUNKS = [
    _chunk("c1", "Mozambique CCDR", "Shocks"),
    _chunk("cx", "Mozambique CCDR", "retido", withheld=True),
    _chunk("c2", "Mozambique CCDR", "Macro"),
    _chunk("c3", "Mozambique CCDR", "Transport"),
]


def test_os_ids_sao_dos_excertos_entregues_pela_ordem():
    assert tools_registry.ids_dos_excertos(_CHUNKS) == {"c1": "e1", "c2": "e2", "c3": "e3"}


def test_as_citacoes_sao_numeradas_pela_ordem_do_texto():
    texto = "Perdas de 5% do PIB [e2]. Estradas em risco [e3, e2]. Províncias [e1]."
    novo, citados = report._com_as_citacoes_numeradas(
        texto, {"retrieved_chunks": _CHUNKS, "trace_id": "t"}
    )
    assert novo == "Perdas de 5% do PIB [1]. Estradas em risco [1, 2]. Províncias [3]."
    assert [c["chunk_id"] for c in citados] == ["c2", "c3", "c1"]


def test_um_id_inventado_sai_do_texto():
    novo, citados = report._com_as_citacoes_numeradas(
        "Frase [e9]. Outra [e1, e9].", {"retrieved_chunks": _CHUNKS, "trace_id": "t"}
    )
    assert novo == "Frase. Outra [1]."
    assert [c["chunk_id"] for c in citados] == ["c1"]


def test_a_nota_de_fontes_usa_os_mesmos_numeros():
    nota = report._sources_note(
        {"locale": "pt", "retrieved_chunks": _CHUNKS}, [_CHUNKS[2], _CHUNKS[0]]
    )
    assert "[1] Mozambique CCDR (2023) — Macro" in nota
    assert "[2] Mozambique CCDR (2023) — Shocks" in nota


def test_a_linha_unica_so_aparece_com_frases_de_texto_sem_citacao():
    """ADR 373: em vez de repetir as frases sem fonte numa lista, uma linha."""
    base = {"locale": "pt", "retrieved_chunks": _CHUNKS, "tool_call_results": {}, "messages": []}
    com_lacuna = {**base, "final_answer": "Perdas de 5% do PIB [e2]. Também agravam a fome."}
    tudo_citado = {**base, "final_answer": "Perdas de 5% do PIB [e2]. Estradas em risco [e3]."}
    so_numeros = {**base, "final_answer": "Perdas de 5% do PIB [e2]. A população é {v1}."}
    with patch.object(report, "_knowledge_mode", return_value=False):
        assert report._frases_sem_citacao(com_lacuna)
        assert not report._frases_sem_citacao(tudo_citado)
        # Uma frase com um número da API tem fonte: os dados, não um documento.
        assert not report._frases_sem_citacao(so_numeros)


def _estado_recusa(texto: str) -> dict:
    return {
        "trace_id": "t",
        "final_answer": texto,
        "retrieved_chunks": _CHUNKS,
        "terminal_reason": None,
        "iteration_count": 2,
        "messages": [],
    }


def test_uma_resposta_rag_sem_nenhuma_citacao_e_recusada():
    texto = "As cheias custam 5% do PIB por ano. As estradas estão em risco."
    assert orchestrator._excertos_por_citar(_estado_recusa(texto)) == ["e1", "e2", "e3"]


def test_uma_resposta_com_uma_citacao_passa():
    texto = "As cheias custam 5% do PIB por ano [e2]. As estradas estão em risco."
    assert orchestrator._excertos_por_citar(_estado_recusa(texto)) == []


def test_excertos_da_mesma_seccao_sao_uma_fonte_so():
    """HI-02 ao vivo: "[1] [2] [3]" e três linhas iguais na nota de fontes."""
    mesma = [_chunk("a", "Vietnam CCDR", "4.3.1"), _chunk("b", "Vietnam CCDR", "4.3.1")]
    novo, citados = report._com_as_citacoes_numeradas(
        "Constraints [e1] [e2]. More [e2].", {"retrieved_chunks": mesma, "trace_id": "t"}
    )
    assert novo == "Constraints [1]. More [1]."
    assert len(citados) == 1


def test_marcadores_seguidos_juntam_se_numa_citacao():
    novo, _ = report._com_as_citacoes_numeradas(
        "Losses [e2] [e1].", {"retrieved_chunks": _CHUNKS, "trace_id": "t"}
    )
    assert novo == "Losses [1, 2]."


def test_com_citacoes_o_aviso_antigo_de_fundamentacao_nao_aparece():
    """ADR 374: a métrica de semelhança dizia "13 afirmações sem suporte" numa
    resposta em que quase todas as frases citavam a fonte (HI2-06)."""
    from src.models.contracts import GroundingReport

    baixa = GroundingReport(enabled=True, score=0.3, unsupported=["a", "b"])
    citada = {"final_answer": "Perdas [e1].", "grounding": baixa}
    sem_citacao = {"final_answer": "Perdas.", "grounding": baixa}
    assert report._low_grounding_shown(citada) is None
    assert report._low_grounding(citada) is baixa  # continua para a fila de análise
    assert report._low_grounding_shown(sem_citacao) is baixa

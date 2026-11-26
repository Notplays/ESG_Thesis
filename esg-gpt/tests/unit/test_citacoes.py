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
    assert nota.index("- Mozambique CCDR (2023) — Macro") < nota.index(
        "- Mozambique CCDR (2023) — Shocks"
    )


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


def test_a_lista_de_fontes_tem_todos_os_documentos_recebidos():
    """ADR 375: os citados primeiro, com o número do texto; depois os outros."""
    nota = report._sources_note({"locale": "pt", "retrieved_chunks": _CHUNKS}, [_CHUNKS[3]])
    assert nota.index("- Mozambique CCDR (2023) — Transport") < nota.index("— Shocks")
    assert "— Shocks" in nota and "— Macro" in nota
    # O retido pelo limiar nunca chegou ao modelo: não é uma fonte consultada.
    assert "— retido" not in nota


def test_sem_citacoes_tira_tambem_o_marcador_do_modelo():
    from src.agents import grounding

    assert grounding.sem_citacoes("Agravam a fome [e1, e2].") == "Agravam a fome."


_PESQUISA = {
    "excerpts": [
        {"id": "e1", "text": "Floods affected 8.5 million people between 1980 and 2020."},
        {
            "id": "e2",
            "text": "natural disasters caused an annual average loss of five percent of GDP. "
            "In 2019, losses amounted to 11.3 percent of GDP.",
        },
    ]
}


def test_um_numero_do_relatorio_num_marcador_e_escrito_pelo_servidor():
    """HI2-01 (ADR 375), três vezes: "11,3 % em 2019" em {v2}, apontado para a
    pesquisa; a frase saía da resposta."""
    texto = "Em 2019 as perdas chegaram a {v2}% do PIB. Outra frase."
    citados = [
        {"placeholder": "v2", "value": 11.3, "source_tool_call_id": "s1", "kind": "measured"},
        {"placeholder": "v9", "value": 1.0, "source_tool_call_id": "f1", "kind": "measured"},
    ]
    novo, restantes = orchestrator._numeros_dos_excertos(texto, citados, {"s1": _PESQUISA}, "t")
    assert novo == "Em 2019 as perdas chegaram a 11.3% do PIB [e2]. Outra frase."
    assert [c["placeholder"] for c in restantes] == ["v9"]


def test_milhoes_declarados_por_extenso_tambem_se_encontram():
    novo, restantes = orchestrator._numeros_dos_excertos(
        "Cheias afetaram {v1} pessoas [e1].",
        [{"placeholder": "v1", "value": 8500000, "source_tool_call_id": "s1"}],
        {"s1": _PESQUISA},
        "t",
    )
    # Com a palavra de escala do relatório: nunca "8.5 pessoas".
    assert novo == "Cheias afetaram 8.5 million pessoas [e1]."
    assert restantes == []


def test_sem_a_palavra_de_escala_o_numero_dividido_nao_se_aceita():
    citado = {"placeholder": "v1", "value": 11300, "source_tool_call_id": "s1"}
    _, restantes = orchestrator._numeros_dos_excertos(
        "Perdas de {v1}.", [citado], {"s1": _PESQUISA}, "t"
    )
    assert restantes == [citado]


def test_um_numero_que_nao_esta_no_excerto_fica_para_a_recusa():
    citado = {"placeholder": "v1", "value": 42.0, "source_tool_call_id": "s1"}
    novo, restantes = orchestrator._numeros_dos_excertos(
        "Perdas de {v1}%.", [citado], {"s1": _PESQUISA}, "t"
    )
    assert novo == "Perdas de {v1}%."
    assert restantes == [citado]


def test_a_lista_de_fontes_escrita_pelo_modelo_sai():
    """HI-03 ao vivo (ADR 375): "Fontes: trechos do …" antes da lista do servidor."""
    texto = (
        "A erosão ameaça o turismo [1]. Fontes: trechos do Cabo Verde CCDR e documentos [1, 2]."
        "\nSources: World Bank CCDR."
    )
    assert report._sem_a_lista_de_fontes_do_modelo(texto) == "A erosão ameaça o turismo [1]."


def test_a_palavra_fonte_a_meio_de_uma_frase_fica():
    texto = "A principal fonte de emissões é a agricultura [1]."
    assert report._sem_a_lista_de_fontes_do_modelo(texto) == texto


def test_na_opcao_a_os_ids_saem_do_texto_e_a_ordem_das_fontes_fica():
    """ADR 376: o leitor não vê números; a lista de fontes leva os citados primeiro."""
    novo, citados = report._com_as_citacoes_numeradas(
        "Perdas [e3]. Estradas [e1, e3].",
        {"retrieved_chunks": _CHUNKS, "trace_id": "t"},
        mostrar=False,
    )
    assert novo == "Perdas. Estradas."
    assert [c["chunk_id"] for c in citados] == ["c3", "c1"]


def test_o_aviso_antigo_nao_aparece_numa_resposta_rag_mesmo_sem_citacoes():
    from src.models.contracts import GroundingReport

    baixa = GroundingReport(enabled=True, score=0.3, unsupported=["a"])
    estado = {"final_answer": "Perdas.", "grounding": baixa, "retrieved_chunks": _CHUNKS}
    with patch.object(report, "_knowledge_mode", return_value=False):
        assert report._low_grounding_shown(estado) is None


def test_a_origem_escrita_pelo_nome_da_ferramenta_tambem_se_confere():
    """HI2-01 ao vivo (ADR 376): "search_esg_documents:call_1" não é um id real."""
    novo, restantes = orchestrator._numeros_dos_excertos(
        "Em 2019 as perdas chegaram a {v1}% do PIB.",
        [
            {
                "placeholder": "v1",
                "value": 11.3,
                "source_tool_call_id": "search_esg_documents:call_1",
            }
        ],
        {"call_real": _PESQUISA},
        "t",
    )
    assert novo == "Em 2019 as perdas chegaram a 11.3% do PIB [e2]."
    assert restantes == []


def test_uma_citacao_da_api_com_id_errado_nao_e_tocada():
    citado = {
        "placeholder": "v1",
        "value": 11.3,
        "source_tool_call_id": "call_inexistente",
        "country_code": "MOZ",
        "indicator_code": "EN.X",
    }
    _, restantes = orchestrator._numeros_dos_excertos(
        "Valor {v1}.", [citado], {"call_real": _PESQUISA}, "t"
    )
    assert restantes == [citado]


def test_uma_frase_que_fala_de_parenteses_retos_sai():
    texto = "Chaque phrase qui suit s'appuie sur les extraits cités entre crochets. Les forêts [1]."
    assert report._sem_a_lista_de_fontes_do_modelo(texto) == "Les forêts [1]."


def test_um_cinco_solto_nao_confirma_cinco_por_cento():
    """HI2-01 ao vivo: um "5" de "Figure 5" não confirma "5 % do PIB"."""
    pesquisa = {"excerpts": [{"id": "e1", "text": "Losses rose sharply (Figure 5)."}]}
    citado = {"placeholder": "v1", "value": 5, "source_tool_call_id": "s1"}
    _, restantes = orchestrator._numeros_dos_excertos(
        "Perdas de {v1}% do PIB.", [citado], {"s1": pesquisa}, "t"
    )
    assert restantes == [citado]


def test_uma_percentagem_com_a_unidade_no_excerto_confirma_se():
    pesquisa = {"excerpts": [{"id": "e1", "text": "losses amounted to 11.3 percent of GDP."}]}
    novo, restantes = orchestrator._numeros_dos_excertos(
        "Perdas de {v1}% do PIB.",
        [{"placeholder": "v1", "value": 11.3, "source_tool_call_id": "s1"}],
        {"s1": pesquisa},
        "t",
    )
    assert novo == "Perdas de 11.3% do PIB [e1]."
    assert restantes == []


def test_cinco_por_cento_por_extenso_confirma_se():
    """HI2-01 ao vivo: o relatório diz "five percent of GDP"."""
    pesquisa = {
        "excerpts": [{"id": "e1", "text": "an annual average loss of five percent of GDP."}]
    }
    novo, restantes = orchestrator._numeros_dos_excertos(
        "Perdas médias de {v1}% do PIB por ano.",
        [{"placeholder": "v1", "value": 5, "source_tool_call_id": "s1"}],
        {"s1": pesquisa},
        "t",
    )
    assert novo == "Perdas médias de 5% do PIB por ano [e1]."
    assert restantes == []


def test_a_nota_do_que_foi_retirado_existe_em_todas_as_linguas():
    """ADR 377: a chave foi apagada por engano e o relatório rebentava com
    KeyError em toda a resposta com cortes (apanhado num teste rápido ao vivo)."""
    from src.i18n import catalog

    estado = {"locale": "pt", "sentence_check": {"ran": True, "removed": [{"sentence": "x"}]}}
    assert "Foram retiradas 1" in report._removed_note(estado)
    for lingua in catalog.SUPPORTED_LOCALES:
        assert "{count}" not in catalog.get("note_removed_unsupported", lingua, count="2")


def test_todas_as_chaves_do_catalogo_usadas_no_codigo_existem():
    """Uma chave apagada só rebentava em produção (ADR 377)."""
    import pathlib
    import re

    from src.i18n import catalog

    usadas = set()
    for ficheiro in pathlib.Path("src").rglob("*.py"):
        usadas |= set(re.findall(r'catalog\.get\(\s*"([a-z_]+)"', ficheiro.read_text()))
    existem = set(catalog._MESSAGES) | set(catalog._REPORT_MESSAGES)
    assert usadas <= existem, sorted(usadas - existem)


def test_restos_das_citacoes_saem():
    """HI2-03 e HI2-06 ao vivo (ADR 377)."""
    assert report._sem_restos_das_citacoes("Citados arriba [e1 6e3].") == "Citados arriba."
    assert (
        report._sem_restos_das_citacoes("Les phrases citent des extraits du rapport :,,. Fin.")
        == "Les phrases citent des extraits du rapport. Fin."
    )
    # Um parêntese reto que não é uma citação fica.
    assert (
        report._sem_restos_das_citacoes("O índice [base 100] subiu.")
        == "O índice [base 100] subiu."
    )

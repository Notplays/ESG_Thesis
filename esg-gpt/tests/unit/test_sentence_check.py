"""Só sai o que os excertos sustentam (ADR 373), sem LLM."""

from unittest.mock import AsyncMock, patch

import pytest

from src.agents import sentence_check

_RESPOSTA = (
    "As cheias custam cerca de 5% do PIB por ano [e2]. "
    "Afectam escolas, centros de saúde e a pesca [e1]. "
    "Também agravam a migração para as cidades. "
    "Em resumo: os impactos são vastos."
)


def _veredicto(label: str, reason: str = "") -> dict:
    return {"sentence": "", "label": label, "excerpt": None, "reason": reason}


@pytest.mark.asyncio
async def test_sai_o_nao_sustentado_e_o_parcial_fica_na_versao_do_juiz():
    """ADR 377: o juiz dá, na MESMA chamada, a versão só com o que tem suporte."""
    julgar = AsyncMock(
        return_value=[
            _veredicto("supported"),
            {
                **_veredicto("partially_supported", "fisheries are not mentioned"),
                "supported_text": "Afectam escolas e centros de saúde.",
            },
            _veredicto("not_supported"),
            _veredicto("no_claim"),
        ]
    )
    with patch.object(sentence_check.grounding_judge, "julgar", julgar):
        texto, rel = await sentence_check.verificar(_RESPOSTA, ["excerto"], [])
    assert texto == (
        "As cheias custam cerca de 5% do PIB por ano [e2]. "
        "Afectam escolas e centros de saúde. Em resumo: os impactos são vastos."
    )
    assert rel["ran"] and len(rel["removed"]) == 1 and len(rel["rewritten"]) == 1
    assert rel["outcomes"] == [{"reason": "fisheries are not mentioned", "outcome": "corrected"}]
    # Uma chamada só, e o juiz julga as frases SEM as citações.
    assert julgar.await_count == 1
    assert "[e2]" not in julgar.await_args.args[0][0]


@pytest.mark.asyncio
async def test_uma_frase_meta_sai_sem_contar_como_sem_suporte():
    """ADR 430: a oferta e o "estes pontos vêm do relatório" saem; a transição
    fica, e a nota ao leitor não as conta como afirmações sem suporte."""
    resposta = (
        "As cheias custam cerca de 5% do PIB por ano. "
        "Em resumo: os impactos são vastos. "
        "Estes pontos vêm do relatório do Banco Mundial. "
        "Se quiser, posso procurar outros países."
    )
    julgar = AsyncMock(
        return_value=[
            _veredicto("supported"),
            _veredicto("no_claim"),
            _veredicto("meta"),
            _veredicto("meta"),
        ]
    )
    with patch.object(sentence_check.grounding_judge, "julgar", julgar):
        texto, rel = await sentence_check.verificar(resposta, ["excerto"], [])
    assert texto == (
        "As cheias custam cerca de 5% do PIB por ano. Em resumo: os impactos são vastos."
    )
    assert rel["removed"] == []
    assert len(rel["meta_removed"]) == 2


@pytest.mark.asyncio
async def test_uma_versao_muito_mais_longa_nao_e_aceite():
    """ADR 378: o juiz pode reescrever, mas uma frase 50 % mais longa já é outra."""
    longa = "Afectam escolas, centros de saúde, estradas, pontes, portos e redes " * 3
    julgar = AsyncMock(
        return_value=[
            _veredicto("supported"),
            {**_veredicto("partially_supported", "x"), "supported_text": longa},
            _veredicto("supported"),
            _veredicto("no_claim"),
        ]
    )
    with patch.object(sentence_check.grounding_judge, "julgar", julgar):
        texto, rel = await sentence_check.verificar(_RESPOSTA, ["excerto"], [])
    assert "escolas" not in texto
    assert rel["outcomes"][0]["outcome"] == "removed_too_long"


@pytest.mark.asyncio
async def test_a_reescrita_de_um_ponto_da_lista_fica_com_o_marcador():
    """ADR 464, HI-01: o ponto reescrito perdia o "- " e saía da lista."""
    julgar = AsyncMock(
        return_value=[
            _veredicto("supported"),
            {**_veredicto("partially_supported", "x"), "supported_text": "Faltam investimentos."},
        ]
    )
    resposta = "- A rede é antiga.\n- Faltam investimentos e técnicos."
    with patch.object(sentence_check.grounding_judge, "julgar", julgar):
        texto, _ = await sentence_check.verificar(resposta, ["excerto"], [])
    assert texto == "- A rede é antiga.\n- Faltam investimentos."


def test_reescrita_aceitavel():
    frase = "Afectam escolas, saúde e a pesca [e1]."
    assert sentence_check.reescrita_aceitavel(frase, "Afectam as escolas e a saúde [e1].")
    # Pode usar palavras novas (o juiz confirma que vêm do excerto).
    assert sentence_check.reescrita_aceitavel(frase, "Danificam escolas e hospitais [e1].")
    assert not sentence_check.reescrita_aceitavel(frase, "")
    assert not sentence_check.reescrita_aceitavel(frase, frase * 2)


@pytest.mark.asyncio
async def test_o_declarado_que_o_juiz_sustenta_fica():
    """Decisão do David (2026-12-01, ADR 386): o juiz leu os excertos; se sustenta
    a frase, a declaração do modelo cai e a frase fica."""
    julgar = AsyncMock(return_value=[_veredicto("supported")] * 3 + [_veredicto("no_claim")])
    with patch.object(sentence_check.grounding_judge, "julgar", julgar):
        texto, rel = await sentence_check.verificar(
            _RESPOSTA, ["excerto"], ["Também agravam a migração para as cidades"]
        )
    assert "migração" in texto
    assert rel["removed"] == []
    assert rel["declared_but_supported"]


@pytest.mark.asyncio
async def test_o_declarado_que_o_juiz_nao_sustenta_sai():
    julgar = AsyncMock(
        return_value=[_veredicto("supported")] * 2
        + [_veredicto("partially_supported"), _veredicto("no_claim")]
    )
    with patch.object(sentence_check.grounding_judge, "julgar", julgar):
        texto, rel = await sentence_check.verificar(
            _RESPOSTA, ["excerto"], ["Também agravam a migração para as cidades"]
        )
    assert "migração" not in texto
    assert rel["removed"][0]["why"] == "declared"


@pytest.mark.asyncio
async def test_a_declaracao_entre_aspas_casa_com_a_frase():
    """ADR 385, HI2-07: o modelo declarou a frase "entre aspas", e com as aspas a
    declaração nunca casava — a frase ficava no texto e a declaração ficava a
    contar como conteúdo não verificado."""
    julgar = AsyncMock(
        return_value=[_veredicto("supported")] * 2
        + [_veredicto("not_supported"), _veredicto("no_claim")]
    )
    with patch.object(sentence_check.grounding_judge, "julgar", julgar):
        texto, rel = await sentence_check.verificar(
            _RESPOSTA, ["excerto"], ['"Também agravam a migração para as cidades."']
        )
    assert "migração" not in texto
    assert rel["removed"][0]["why"] == "declared"


@pytest.mark.asyncio
async def test_uma_falha_do_juiz_devolve_a_resposta_como_estava():
    with patch.object(
        sentence_check.grounding_judge, "julgar", AsyncMock(side_effect=RuntimeError)
    ):
        texto, rel = await sentence_check.verificar(_RESPOSTA, ["excerto"], [])
    assert texto == _RESPOSTA
    assert rel["ran"] is False


def test_uma_linha_de_lista_que_fica_vazia_desaparece():
    texto = "Riscos:\n- Cheias fluviais [e1].\n- Secas no sul.\nFim."
    assert sentence_check._sem_as_frases(texto, {"- Secas no sul.": ""}) == (
        "Riscos:\n- Cheias fluviais [e1].\nFim."
    )


def test_os_prompts_do_juiz_e_da_reescrita_formatam_sem_erro():
    """A 1.0.0 da reescrita tinha "{v1}" literal nas instruções, e o `format`
    rebentava com KeyError em todas as respostas com parciais (piloto ADR 373)."""
    import pathlib

    pasta = pathlib.Path("src/agents/prompts")
    for nome in (
        "grounding_judge_v1.6.0.md",
        "supported_rewrite_v1.0.1.md",
    ):
        texto = (pasta / nome).read_text().format(excerpts="[1] x", sentences="[1] y")
        assert "{v1}" in texto or "grounding_judge" in nome


def test_a_taxa_de_intervencao_do_juiz_resume_as_execucoes():
    """ADR 379: a métrica de fundamentação vem do juiz que já corre na resposta."""
    from evals.run_full import intervencao_do_juiz

    resultados = [
        {
            "verificacao_frases": [
                {
                    "frases": 10,
                    "rotulos": {"supported": 8, "partially_supported": 2},
                    "reescritas": 2,
                    "retiradas": 0,
                    "afirmacoes": 20,
                    "afirmacoes_sustentadas": 18,
                }
            ]
        },
        {
            "verificacao_frases": [
                {
                    "frases": 10,
                    "rotulos": {"supported": 9, "not_supported": 1},
                    "reescritas": 0,
                    "retiradas": 1,
                    "afirmacoes": 10,
                    "afirmacoes_sustentadas": 9,
                }
            ]
        },
        {
            "verificacao_frases": [
                {
                    "frases": 5,
                    "rotulos": {"supported": 5},
                    "reescritas": 0,
                    "retiradas": 0,
                    "afirmacoes": 10,
                    "afirmacoes_sustentadas": 10,
                }
            ]
        },
        {"verificacao_frases": []},
    ]
    t = intervencao_do_juiz(resultados)
    assert t["respostas"] == 3 and t["frases"] == 25
    assert t["frases_reescritas"] == 0.08 and t["frases_retiradas"] == 0.04
    assert t["frases_intactas"] == 0.88
    assert t["respostas_com_intervencao"] == round(2 / 3, 3)
    # Fidelidade: 37 de 40 afirmações; por resposta, média de 0,9 / 0,9 / 1,0.
    assert t["fidelidade"] == round(37 / 40, 3)
    assert t["fidelidade_media_por_resposta"] == round((0.9 + 0.9 + 1.0) / 3, 3)
    assert t["respostas_fundamentadas"] == round(1 / 3, 3)
    assert intervencao_do_juiz([{"verificacao_frases": []}]) is None


@pytest.mark.asyncio
async def test_o_relatorio_soma_as_afirmacoes_do_juiz():
    julgar = AsyncMock(
        return_value=[
            {**_veredicto("supported"), "claims": 2, "supported_claims": 2},
            {
                **_veredicto("partially_supported", "x"),
                "supported_text": "Afectam escolas.",
                "claims": 3,
                "supported_claims": 2,
            },
            {**_veredicto("supported"), "claims": 1, "supported_claims": 1},
            {**_veredicto("no_claim"), "claims": 0, "supported_claims": 0},
        ]
    )
    with patch.object(sentence_check.grounding_judge, "julgar", julgar):
        _, rel = await sentence_check.verificar(_RESPOSTA, ["excerto"], [])
    assert rel["claims"] == 6 and rel["supported_claims"] == 5


@pytest.mark.asyncio
async def test_after_the_judge_a_declaration_no_longer_marks_the_answer(monkeypatch):
    """ADR 386, HI2-07: o modelo declarou um COMENTÁRIO sobre uma frase, que
    nunca casava, e a resposta saía "não verificada" com o juiz a sustentar tudo."""
    from src.agents import verifier

    monkeypatch.setattr(sentence_check, "_sentence_check_enabled", True)
    julgar = AsyncMock(return_value=[_veredicto("supported")] * 3 + [_veredicto("no_claim")])
    estado = {
        "trace_id": "t",
        "final_answer": _RESPOSTA,
        "retrieved_chunks": [{"text": "excerto"}],
        "unsupported_parts": ["A afirmação de que 'os impactos são vastos' é uma opinião."],
    }
    with (
        patch.object(sentence_check.grounding_judge, "julgar", julgar),
        patch("src.tools.audit.record_event", AsyncMock()),
    ):
        novo = await verifier._check_sentences(estado)
    assert novo["unsupported_parts"] == []


@pytest.mark.asyncio
async def test_as_fontes_sao_os_excertos_que_o_juiz_deu(monkeypatch):
    """ADR 430: o excerto de cada frase que fica é o do juiz, e a semelhança por
    embeddings não corre."""
    from src.agents import grounding, verifier

    monkeypatch.setattr(sentence_check, "_sentence_check_enabled", True)
    julgar = AsyncMock(
        return_value=[
            {**_veredicto("supported"), "excerpt": 2},
            {
                **_veredicto("partially_supported"),
                "excerpt": 1,
                "supported_text": "Afectam escolas e centros de saúde.",
            },
            _veredicto("not_supported"),
            _veredicto("no_claim"),
        ]
    )
    estado = {
        "trace_id": "t",
        "final_answer": _RESPOSTA,
        "retrieved_chunks": [
            {"chunk_id": "c1", "text": "um"},
            {"chunk_id": "cx", "text": "retido", "withheld": True},
            {"chunk_id": "c2", "text": "dois"},
        ],
        "unsupported_parts": [],
        "cited_values": [],
        "tool_call_results": {},
    }
    semelhanca = AsyncMock()
    with (
        patch.object(sentence_check.grounding_judge, "julgar", julgar),
        patch("src.tools.audit.record_event", AsyncMock()),
        patch.object(grounding, "score_answer", semelhanca),
        patch.object(verifier, "_verify_enabled", False),
    ):
        novo = await verifier.run(estado)
    semelhanca.assert_not_awaited()
    fontes = {(s.sentence, s.best_chunk_id) for s in novo["grounding"].sentences}
    assert fontes == {
        ("As cheias custam cerca de 5% do PIB por ano [e2].", "c2"),
        ("Afectam escolas e centros de saúde.", "c1"),
    }
    assert novo["grounding"].enabled and not novo["grounding"].skipped


@pytest.mark.asyncio
async def test_com_o_juiz_em_falha_corre_a_semelhanca(monkeypatch):
    from src.agents import grounding, verifier
    from src.models.contracts import GroundingReport

    monkeypatch.setattr(sentence_check, "_sentence_check_enabled", True)
    estado = {
        "trace_id": "t",
        "final_answer": _RESPOSTA,
        "retrieved_chunks": [
            {"chunk_id": "c1", "text": "um", "score": 0.9, "document_id": "d", "metadata": {}}
        ],
        "unsupported_parts": [],
        "cited_values": [],
        "tool_call_results": {},
    }
    semelhanca = AsyncMock(return_value=GroundingReport(enabled=True, score=0.8))
    with (
        patch.object(sentence_check.grounding_judge, "julgar", AsyncMock(side_effect=RuntimeError)),
        patch("src.tools.audit.record_event", AsyncMock()),
        patch.object(grounding, "score_answer", semelhanca),
        patch.object(verifier, "_verify_enabled", False),
    ):
        novo = await verifier.run(estado)
    semelhanca.assert_awaited_once()
    assert novo["grounding"].score == 0.8


@pytest.mark.asyncio
async def test_uma_abertura_de_lista_que_cita_a_fonte_fica():
    """ADR 430: "segundo o relatório X, incluem:" abre a lista; sem ela a resposta
    começava num item."""
    resposta = "Os riscos, segundo o relatório X, incluem:\n- Secas mais longas."
    julgar = AsyncMock(return_value=[_veredicto("meta"), _veredicto("supported")])
    with patch.object(sentence_check.grounding_judge, "julgar", julgar):
        texto, rel = await sentence_check.verificar(resposta, ["excerto"], [])
    assert texto == resposta
    assert not rel.get("meta_removed")


def _estado_com_numero_sem_fonte() -> dict:
    from src.agents import verifier

    estado = {
        "trace_id": "t",
        "final_answer": (
            "O PIB per capita de Portugal foi 31 742 USD em 2023. A tendência é de subida."
        ),
        "tool_call_results": {
            "c1": {"indicator": "NY.GDP.PCAP.CD", "value": 27331.2, "year": 2023}
        },
        "retrieved_chunks": [],
        "sentence_check": None,
    }
    return {**estado, "verification": verifier._conferir_a_prosa(estado, checked_count=0)}


@pytest.mark.asyncio
async def test_um_numero_sem_fonte_vai_ao_juiz_e_sai(monkeypatch):
    """ADR 435: em vez de sair com a nota dos valores sem fonte, a frase vai ao juiz,
    contra os resultados das ferramentas, e o que ele não sustenta sai."""
    from src.agents import verifier

    monkeypatch.setattr(sentence_check, "_sentence_check_enabled", True)
    estado = _estado_com_numero_sem_fonte()
    assert estado["verification"].prose_unsourced
    julgar = AsyncMock(return_value=[_veredicto("not_supported")])
    with (
        patch.object(sentence_check.grounding_judge, "julgar", julgar),
        patch("src.tools.audit.record_event", AsyncMock()),
    ):
        novo = await verifier._julgar_numeros_sem_fonte(estado)
    # Só a frase do número vai ao juiz, e as fontes são os resultados das ferramentas.
    assert julgar.await_args.args[0] == ["O PIB per capita de Portugal foi 31 742 USD em 2023."]
    assert "27331.2" in julgar.await_args.args[1][0]
    assert novo["final_answer"] == "A tendência é de subida."
    assert novo["verification"].prose_unsourced == []
    assert novo["sentence_check"]["ran"] and len(novo["sentence_check"]["removed"]) == 1


@pytest.mark.asyncio
async def test_o_que_o_juiz_sustenta_fica_e_perde_a_nota(monkeypatch):
    """ADR 443 (decisão do David): o número que a régua não
    explica vai ao juiz; o que ele sustenta fica, sem a nota "não confere com
    fonte nenhuma". A tolerância da régua não muda."""
    from src.agents import verifier

    monkeypatch.setattr(sentence_check, "_sentence_check_enabled", True)
    estado = _estado_com_numero_sem_fonte()
    julgar = AsyncMock(return_value=[_veredicto("supported")])
    with (
        patch.object(sentence_check.grounding_judge, "julgar", julgar),
        patch("src.tools.audit.record_event", AsyncMock()),
    ):
        novo = await verifier._julgar_numeros_sem_fonte(estado)
    assert novo["final_answer"] == estado["final_answer"]
    assert estado["verification"].prose_unsourced
    assert novo["verification"].prose_unsourced == []


@pytest.mark.asyncio
async def test_se_o_juiz_ja_julgou_todas_as_frases_nao_corre_outra_vez(monkeypatch):
    from src.agents import verifier

    monkeypatch.setattr(sentence_check, "_sentence_check_enabled", True)
    estado = {
        **_estado_com_numero_sem_fonte(),
        "sentence_check": {"ran": True, "all_sentences": True, "removed": []},
    }
    julgar = AsyncMock()
    with patch.object(sentence_check.grounding_judge, "julgar", julgar):
        novo = await verifier._julgar_numeros_sem_fonte(estado)
    julgar.assert_not_awaited()
    assert novo is estado


def test_a_segunda_passagem_soma_ao_relatorio_do_juiz():
    from src.agents import verifier

    junto = verifier._juntar_relatorios(
        {"ran": True, "removed": [{"sentence": "a"}], "labels": {"supported": 2}, "sentences": 3},
        {
            "ran": True,
            "removed": [{"sentence": "b"}],
            "labels": {"supported": 1, "not_supported": 1},
            "sentences": 2,
        },
    )
    assert [r["sentence"] for r in junto["removed"]] == ["a", "b"]
    assert junto["labels"] == {"supported": 3, "not_supported": 1}
    assert junto["sentences"] == 5

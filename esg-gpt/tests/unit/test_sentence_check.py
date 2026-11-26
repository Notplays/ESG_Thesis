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
async def test_uma_versao_que_acrescenta_palavras_nao_e_aceite():
    """O caso do HI-01: a "reescrita" trocou o conteúdo por outro do excerto."""
    julgar = AsyncMock(
        return_value=[
            _veredicto("supported"),
            {
                **_veredicto("partially_supported", "x"),
                "supported_text": "A frota é uma das mais poluentes do mundo.",
            },
            _veredicto("supported"),
            _veredicto("no_claim"),
        ]
    )
    with patch.object(sentence_check.grounding_judge, "julgar", julgar):
        texto, rel = await sentence_check.verificar(_RESPOSTA, ["excerto"], [])
    assert "escolas" not in texto and "poluentes" not in texto
    assert rel["outcomes"][0]["outcome"] == "removed_not_a_deletion"


def test_so_apagou():
    assert sentence_check.so_apagou(
        "Afectam escolas, saúde e a pesca [e1].", "Afectam escolas e saúde [e1]."
    )
    assert not sentence_check.so_apagou("Afectam escolas e a pesca.", "Afectam hospitais.")
    assert not sentence_check.so_apagou("Afectam escolas.", "")


@pytest.mark.asyncio
async def test_o_declarado_pelo_modelo_sai_mesmo_que_o_juiz_o_aceite():
    julgar = AsyncMock(return_value=[_veredicto("supported")] * 3 + [_veredicto("no_claim")])
    with patch.object(sentence_check.grounding_judge, "julgar", julgar):
        texto, rel = await sentence_check.verificar(
            _RESPOSTA, ["excerto"], ["Também agravam a migração para as cidades"]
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
        "grounding_judge_v1.1.0.md",
        "grounding_judge_v1.2.0.md",
        "supported_rewrite_v1.0.1.md",
    ):
        texto = (pasta / nome).read_text().format(excerpts="[1] x", sentences="[1] y")
        assert "{v1}" in texto or "grounding_judge" in nome

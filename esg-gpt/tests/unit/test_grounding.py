"""Grounding scoring (Fase 4.5). No LLM on this path by design, so these
tests mock only the embeddings call — the scoring itself is real.

The embedding stub returns orthogonal unit vectors keyed by an exact text
match, which makes the two halves of the blended score separable: a test
about lexical overlap is not quietly passing on embedding similarity.
"""

from unittest.mock import AsyncMock, patch

import pytest

from src.agents import grounding
from src.models.contracts import RankedChunk


def _chunk(chunk_id: str, text: str) -> RankedChunk:
    return RankedChunk(chunk_id=chunk_id, text=text, score=0.9, rerank_score=0.8)


def _embedder(similar: bool):
    """similar=True → every vector identical (cosine 1); False → orthogonal."""

    async def embed(texts: list[str]) -> list[list[float]]:
        if similar:
            return [[1.0, 0.0] for _ in texts]
        return [[1.0, 0.0] if i == 0 else [0.0, 1.0] for i, _ in enumerate(texts)]

    return embed


@pytest.mark.asyncio
async def test_an_answer_that_follows_its_sources_scores_high():
    chunks = [_chunk("c1", "Urban air quality worsened across large cities.")]
    with patch.object(grounding.embeddings, "embed", _embedder(similar=True)):
        report = await grounding.score_answer("Urban air quality worsened.", chunks)

    assert report.score >= grounding.GROUNDING_THRESHOLD
    assert report.unsupported == []
    assert report.sentences[0].best_chunk_id == "c1"


@pytest.mark.asyncio
async def test_a_claim_the_sources_do_not_carry_is_listed_as_unsupported():
    """The proposal's own example: the chunk says air quality worsened, the
    answer adds a cause that is nowhere in it."""
    chunks = [_chunk("c1", "Urban air quality worsened across large cities.")]
    with patch.object(grounding.embeddings, "embed", _embedder(similar=False)):
        report = await grounding.score_answer(
            "Industrial expansion caused the decline, according to modelling.", chunks
        )

    assert report.score < grounding.GROUNDING_THRESHOLD
    assert len(report.unsupported) == 1


@pytest.mark.asyncio
async def test_a_true_statement_absent_from_the_sources_still_scores_low():
    """Grounding measures support by sources, not truth — the distinction
    the thesis rests on, so it is pinned here rather than assumed."""
    chunks = [_chunk("c1", "The report describes methodology for PM2.5 sampling.")]
    with patch.object(grounding.embeddings, "embed", _embedder(similar=False)):
        report = await grounding.score_answer("Water boils at one hundred degrees.", chunks)

    assert report.unsupported == ["Water boils at one hundred degrees."]


@pytest.mark.asyncio
async def test_no_chunks_is_knowledge_mode_not_a_failing_score():
    """Scoring zero here would count Knowledge Mode as a groundedness
    failure it cannot avoid, and inflate nothing but the failure rate."""
    report = await grounding.score_answer("Anything at all.", [])

    assert report.skipped
    assert report.reason == "no_corpus_coverage"
    assert report.score is None


@pytest.mark.asyncio
async def test_an_embedding_outage_degrades_to_unscored_not_to_an_exception():
    chunks = [_chunk("c1", "Any text.")]
    with patch.object(grounding.embeddings, "embed", AsyncMock(side_effect=RuntimeError("down"))):
        report = await grounding.score_answer("Any sentence here.", chunks)

    assert report.skipped
    assert report.reason == "embeddings_unavailable"


@pytest.mark.asyncio
async def test_sentences_without_words_are_not_scored():
    """Bare figures have their own verifier, against the API."""
    chunks = [_chunk("c1", "Air quality worsened.")]
    with patch.object(grounding.embeddings, "embed", _embedder(similar=True)):
        report = await grounding.score_answer("14.9. Air quality worsened.", chunks)

    assert [entry.sentence for entry in report.sentences] == ["Air quality worsened."]


@pytest.mark.asyncio
async def test_grounding_can_be_switched_off():
    with patch.object(grounding, "_grounding_enabled", False):
        report = await grounding.score_answer("x", [_chunk("c1", "y")])

    assert not report.enabled
    assert report.reason == "disabled"


def test_a_sentence_carrying_a_value_placeholder_is_not_scored():
    """O número vem da API e o verificador numérico já o conferiu contra o
    snapshot. Pontuá-lo aqui seria castigá-lo por não aparecer num documento
    — o corpus não contém as séries do Banco Mundial — e uma resposta mista
    (um valor verificado mais uma explicação) sairia de baixa confiança
    justamente pela metade mais fiável que tem."""
    frases = grounding._qualitative_sentences(
        "A área florestal era {v1}% em 2023. A queda seguiu-se à reforma do uso do solo."
    )

    assert frases == ["A queda seguiu-se à reforma do uso do solo."]


def test_an_answer_that_is_only_values_has_no_qualitative_content():
    assert grounding._qualitative_sentences("Portugal: {v1}%. Brasil: {v2}%.") == []


# --- ADR 371: frases inteiras e marcadores com partes ------------------------


def test_abreviaturas_nao_partem_a_frase():
    """HI2-10/HX2-04: "(cit. mesma fonte, sec. 5.2)" saía como fragmento. Sem
    lista de palavras (ADR 430): continua porque o que vem a seguir é minúscula
    ou dígito, em qualquer língua."""
    from src.agents import grounding

    texto = (
        "A perda pressiona as famílias pobres (cit. mesma fonte, sec. 5.2). "
        "Las pérdidas (p. ej. la sequía) son altas. "
        "Die Verluste (z. B. die Dürre) sind hoch. "
        "Потери (т. е. засуха) высоки. "
        "- Proteção contra riscos climáticos."
    )
    assert grounding._qualitative_sentences(texto) == [
        "A perda pressiona as famílias pobres (cit. mesma fonte, sec. 5.2).",
        "Las pérdidas (p. ej. la sequía) son altas.",
        "Die Verluste (z. B. die Dürre) sind hoch.",
        "Потери (т. е. засуха) высоки.",
        "- Proteção contra riscos climáticos.",
    ]


def test_os_terminadores_cjk_partem_sem_espaco():
    from src.agents import grounding

    assert grounding._split_sentences("森林が減少した。政府は対策を講じた。") == [
        "森林が減少した。",
        "政府は対策を講じた。",
        "",
    ]


def test_cada_linha_e_uma_frase():
    """ADR 430: uma atribuição, um título e uma lista sem pontos finais eram uma
    "frase" só; marcada `meta`, a medida do Vietname saía com ela."""
    from src.agents import grounding

    texto = "(Fonte: Brazil CCDR, 2023)\n\nViet Nam:\n- Pagamentos PFES a agricultores"
    assert grounding._qualitative_sentences(texto) == [
        "(Fonte: Brazil CCDR, 2023)",
        "Viet Nam:",
        "- Pagamentos PFES a agricultores",
    ]


def test_uma_frase_nao_acaba_dentro_de_um_parentese():
    """ADR 464, HI-01: o juiz tirou "(por ex." e ficou "IRP2019) que preveem...".
    Um parêntese que nunca fecha não prende o resto da linha."""
    from src.agents import grounding

    assert grounding._split_sentences("Há planos (por ex. IRP2019) que preveem isso. É lento.") == [
        "Há planos (por ex. IRP2019) que preveem isso.",
        "É lento.",
    ]
    assert grounding._split_sentences("Há planos (por exemplo. Outro ponto.") == [
        "Há planos (por exemplo.",
        "Outro ponto.",
    ]


def test_um_marcador_com_parte_tira_a_frase_da_fundamentacao():
    """HI-05: "over {v1_count} people" entrava como prosa do modelo."""
    from src.agents import grounding

    texto = "Over {v1_count} people face water scarcity. Droughts hit agriculture. Em {v1:year}."
    assert grounding._qualitative_sentences(texto) == ["Droughts hit agriculture."]

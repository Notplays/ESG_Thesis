"""Grounding — does the answer's prose follow the retrieved sources?
(Fase 4.5, proposta §5.2.)

**Not a truth check.** A true statement that is absent from the retrieved
chunks scores low, and that is the intended reading: the claim is
unsupported BY THE SOURCES. That is exactly what the user is warned about,
and the distinction is the one the proposal makes explicitly.

**No LLM on this path.** The proposal's continuous signal is "embedding
similarity + lexical overlap, cheap, no additional LLM calls" (§5.2), with
an LLM judge reserved for the low-confidence path only. The wording there
calls this "the RAGAS faithfulness method", which is loose: RAGAS's own
`faithfulness` IS an LLM judge. What is borrowed is the IDEA — check
support claim by claim — not the implementation. Worth stating precisely
in the thesis; an examiner who knows RAGAS will notice.

Runs in `verify`, BEFORE `report` appends its deterministic notes, so what
is scored is the model's own prose and never our own added text.

Every threshold here is PROVISIONAL. Calibrate against the development set
of Fase 4.0 and record the numbers in an ADR, like every other threshold in
this project.
"""

import logging
import math
import os
import re

from src.models.contracts import GroundingReport, RankedChunk, SentenceGrounding
from src.tools import embeddings

logger = logging.getLogger(__name__)

# Below this, the answer is delivered WITH a low-confidence warning and
# queued for later annotation — never blocked (proposta §5.2).
GROUNDING_THRESHOLD = 0.75

# Two weak signals, deliberately combined. Embeddings catch a paraphrase
# that shares no words; lexical overlap catches a named entity or figure
# the embedding smooths away. Either alone is easy to fool in one of those
# two directions.
_EMBEDDING_WEIGHT = 0.5

# Fim de frase sem lista de palavras (ADR 430): um terminador seguido de espaço,
# ou um terminador CJK, que não leva espaço. Quem decide é o carácter seguinte
# (ver `_split_sentences`), como na segmentação do Unicode (UAX #29).
_SENTENCE_END = re.compile(r"[.!?]\s+|[。！？]\s*")
# A sentence carrying a {vN} placeholder is sourced in the OTHER channel:
# its figure comes from the API and the numeric verifier already checked it
# against the snapshot. Scoring it here would punish it for not appearing in
# a document — the corpus does not contain the World Bank's series — and a
# mixed answer (a verified figure plus an explanation) would come out
# low-confidence for the half that is the most reliable part of it.
# Any placeholder, parts included: `{v1}`, `{v1_count}`, `{v1_year}`,
# `{v1:last_year}`. The first version matched only `{v1}`, so a sentence with
# a verified count ("over {v1_count} people facing water scarcity", HI-05) was
# scored against the excerpts as if its figure were the model's (ADR 371).
_VALUE_PLACEHOLDER = re.compile(r"\{[A-Za-z][A-Za-z0-9_]*(?::[A-Za-z_]+)?\}")
# Language-agnostic on purpose: the corpus and the answers span 47 locales,
# so there is no stopword list here. Common words do inflate the overlap,
# which is why it is only half the score and why the threshold is
# calibrated rather than assumed.
_TOKEN = re.compile(r"\w{3,}", re.UNICODE)

_grounding_enabled: bool | None = None


def is_grounding_enabled() -> bool:
    global _grounding_enabled
    if _grounding_enabled is None:
        _grounding_enabled = os.environ.get("GROUNDING_ENABLED", "true").strip().lower() in {
            "1",
            "true",
            "yes",
        }
    return _grounding_enabled


def _qualitative_sentences(answer: str) -> list[str]:
    """Sentences worth scoring. Two exclusions, both because the numbers
    have their own verifier, which checks them against the API rather than
    against prose: a fragment with no letters (a bare figure, a bullet of
    digits), and any sentence carrying a {vN} placeholder.

    Scored on the MODEL's prose, with the placeholders still in it — report.py
    fills them later. That ordering is what makes the second exclusion
    possible at all: once filled, a sentence sourced from the API is
    indistinguishable from one the model wrote freely."""
    sentences = []
    for raw in _split_sentences(answer or ""):
        sentence = raw.strip()
        if not sentence or not _TOKEN.search(sentence):
            continue
        if _VALUE_PLACEHOLDER.search(sentence):
            continue
        sentences.append(sentence)
    return sentences


_CITACOES = re.compile(r"\s*\[e\d+(?:\s*,\s*e\d+)*\]")
# A frase que o modelo diz ser do seu conhecimento (ADR 375).
_DO_MODELO = re.compile(r"\s*\[m\]")


def sem_citacoes(sentence: str) -> str:
    """A frase sem os marcadores de origem: "[e2]", "[e1, e3]" e "[m]"."""
    return _DO_MODELO.sub("", _CITACOES.sub("", sentence))


def citacoes(sentence: str) -> list[str]:
    """Os ids de excerto que a frase cita, pela ordem."""
    return [
        e.strip() for m in _CITACOES.finditer(sentence) for e in m.group().strip(" []").split(",")
    ]


def _split_sentences(text: str) -> list[str]:
    """Each line on its own, then split at . ! ? followed by space, or at 。！？ —
    except when the next character is lowercase, a digit or a closing bracket,
    none of which starts a sentence in any cased script, or when the period
    follows a single letter.

    The line comes first (ADR 430): an item of a list has no full stop before
    the next, and "Source: the Brazil CCDR (2023)" + "Viet Nam:" + a bullet
    were one "sentence"; the judge labelled it `meta` and the bullet went with
    it. Measured: a Vietnam measure lost, and its heading.

    No abbreviation list (ADR 430; ADR 371 had one, in Portuguese and English
    only): "sec. 5.2" and "p. ej. la" continue because of what follows,
    "z. B." because "z" is a single letter. Nor does a sentence end inside a
    parenthesis that closes later on the line (ADR 464): "(por ex. IRP2019)" was
    cut in two, the judge removed the first half, and the answer kept
    "IRP2019) que preveem...". Outside a parenthesis "por ex. PAYGO" still splits."""
    partes: list[str] = []
    for linha in text.split("\n"):
        inicio = 0
        for fim in _SENTENCE_END.finditer(linha):
            seguinte = linha[fim.end() : fim.end() + 1]
            if seguinte and (seguinte.islower() or seguinte.isdigit() or seguinte in ")]"):
                continue
            # Uma letra sozinha antes do ponto é uma abreviatura ou uma inicial
            # em qualquer língua ("z. B.", "J. Smith"), não o fim de uma frase.
            antes = linha[inicio : fim.start()].split()
            if fim.group().startswith(".") and antes and len(antes[-1].lstrip("(\"'«“")) == 1:
                continue
            aberto = linha[inicio : fim.start()]
            if aberto.count("(") > aberto.count(")") and ")" in linha[fim.end() :]:
                continue
            partes.append(linha[inicio : fim.start() + 1])
            inicio = fim.end()
        partes.append(linha[inicio:])
    return partes


def _lexical_overlap(sentence: str, chunk_text: str) -> float:
    """Containment, not Jaccard: what fraction of the SENTENCE's words
    appear in the chunk. Jaccard would punish a long chunk for being long,
    which is the normal case — one sentence against a whole passage."""
    sentence_tokens = {t.lower() for t in _TOKEN.findall(sentence)}
    if not sentence_tokens:
        return 0.0
    chunk_tokens = {t.lower() for t in _TOKEN.findall(chunk_text)}
    return len(sentence_tokens & chunk_tokens) / len(sentence_tokens)


def _cosine(a: list[float], b: list[float]) -> float:
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(x * x for x in b))
    if not norm_a or not norm_b:
        return 0.0
    # Clamped to [0, 1]: a negative cosine and no similarity at all mean the
    # same thing here — unsupported — and a negative would otherwise drag a
    # sentence's blended score below what no support alone would give.
    return max(0.0, sum(x * y for x, y in zip(a, b, strict=True)) / (norm_a * norm_b))


def _skipped(reason: str, *, enabled: bool = True) -> GroundingReport:
    return GroundingReport(enabled=enabled, skipped=True, reason=reason)


async def score_answer(answer: str, chunks: list[RankedChunk]) -> GroundingReport:
    """One report per answer. Never raises: a grounding failure must not
    cost the user an answer that is already written, the same discipline
    the audit writes follow."""
    if not is_grounding_enabled():
        return _skipped("disabled", enabled=False)
    if not chunks:
        # Knowledge Mode: nothing to check against, so the answer carries
        # its own mandatory flag and stays OUT of the groundedness metric
        # (§7.2) rather than counting as a failure it cannot avoid.
        return _skipped("no_corpus_coverage")

    sentences = _qualitative_sentences(answer)
    if not sentences:
        return _skipped("no_qualitative_content")

    # Sem as citações "[e2]" (ADR 372): são do servidor, não do conteúdo, e a
    # frase gravada mantém-nas para se medir a cobertura das citações.
    limpas = [sem_citacoes(s) for s in sentences]
    try:
        vectors = await embeddings.embed([*limpas, *(chunk.text for chunk in chunks)])
    except Exception:  # noqa: BLE001 - degrade to unscored, never fail the turn
        logger.exception("grounding_embeddings_unavailable")
        return _skipped("embeddings_unavailable")

    sentence_vectors = vectors[: len(sentences)]
    chunk_vectors = vectors[len(sentences) :]

    scored: list[SentenceGrounding] = []
    for sentence, limpa, sentence_vector in zip(sentences, limpas, sentence_vectors, strict=True):
        best_score, best_chunk_id = 0.0, None
        for chunk, chunk_vector in zip(chunks, chunk_vectors, strict=True):
            blended = _EMBEDDING_WEIGHT * _cosine(sentence_vector, chunk_vector) + (
                1 - _EMBEDDING_WEIGHT
            ) * _lexical_overlap(limpa, chunk.text)
            if blended > best_score:
                best_score, best_chunk_id = blended, chunk.chunk_id
        scored.append(
            SentenceGrounding(sentence=sentence, score=best_score, best_chunk_id=best_chunk_id)
        )

    # The mean, not the minimum: one weakly-supported aside should not mark
    # a whole well-sourced answer, and the sentences below threshold are
    # listed separately anyway — that list is what the warning names.
    overall = sum(entry.score for entry in scored) / len(scored)
    return GroundingReport(
        enabled=True,
        score=round(overall, 3),
        sentences=scored,
        unsupported=[e.sentence for e in scored if e.score < GROUNDING_THRESHOLD],
        chunk_ids=[chunk.chunk_id for chunk in chunks],
    )

"""Answer Relevancy e Context Precision, descritivas, sobre as corridas congeladas (ADR 434).

Nenhuma corrida nova do sistema: lê as respostas e os ids dos excertos gravados pelo
`run_full`, vai buscar o texto dos excertos ao corpus que essas corridas usaram, e pede a
um juiz LLM um rótulo por frase ou por excerto. Fora da Holm e das hipóteses.

- Answer Relevancy (à DeepEval): frases da resposta que tratam da pergunta / frases.
  Uma frase ambígua conta como relevante, como na DeepEval.
- Context Precision (à RAGAS, sem referência): média de P@k nas posições relevantes
  dos excertos que chegaram ao modelo. O juiz vê só a pergunta, não a resposta, para
  que o rótulo de um excerto seja o mesmo em todas as condições: cada excerto único
  de uma pergunta é julgado uma vez e o rótulo serve às quatro condições.

    uv run --env-file .env python -m evals.metricas_juiz --saida evals/runs/fase7/metricas_juiz.json
"""

import argparse
import asyncio
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from evals.estatistica import bootstrap_diferenca
from src.agents.grounding import _split_sentences
from src.i18n import catalog
from src.tools import llm
from src.tools.qdrant import get_client

RUNS = Path("evals/runs/fase7")
CONDICOES = {
    "C0": [RUNS / "condicoes/C0/retido1.json", RUNS / "condicoes/C0/retido2.json"],
    "C1": [RUNS / "condicoes/C1/retido1.json", RUNS / "condicoes/C1/retido2.json"],
    "C2": sorted(f for f in (RUNS / "base2").glob("base_retido*.json") if ".meta" not in f.name),
    "C3": [RUNS / "condicoes/C3/retido1.json", RUNS / "condicoes/C3/retido2.json"],
}
SISTEMA = [
    RUNS / "condicoes/completo_final/retido1.json",
    RUNS / "condicoes/completo_final/retido2.json",
]
DATASETS = ["evals/retido1_dataset.yaml", "evals/retido2_dataset.yaml"]
INTERPRETATIVAS = {"interpretive", "mixed"}
COLECCAO = "esg_corpus_v4"  # a das corridas (corpus_alias nos .meta.json)
VERSAO = "metricas_juiz:1.1.0"

PROMPT_RELEVANCIA = """You judge whether each sentence of a chatbot answer addresses the question.

Question:
{question}

Sentences:
{sentences}

For each sentence give one label:
- "yes": it answers, supports or qualifies the answer to this question (including a direct
  statement that the data or documents do not cover it).
- "no": it is off-topic, or an offer, greeting or remark that does not address the question.
- "idk": a heading, fragment or transition you cannot judge on its own.
Judge relevance only, not correctness."""

PROMPT_CONTEXTO = """You judge whether each document excerpt is useful to answer the question.

Question:
{question}

Excerpts:
{excerpts}

For each excerpt give "yes" if it contains information that would help answer the question,
"no" otherwise. Judge usefulness for THIS question, not general topic overlap."""


class Rotulo(BaseModel):
    item: int = Field(description="1-based number of the sentence or excerpt")
    label: Literal["yes", "no", "idk"]


class Rotulos(BaseModel):
    verdicts: list[Rotulo]


def _numerados(textos: Sequence[str]) -> str:
    return "\n\n".join(f"[{i}] {t}" for i, t in enumerate(textos, start=1))


async def _rotular(prompt: str, n: int) -> list[str | None]:
    c = await llm.complete(
        prompt, response_model=Rotulos, prompt_version=VERSAO, reasoning_effort="low"
    )
    por = {v.item: v.label for v in c.parsed.verdicts}
    return [por.get(i) for i in range(1, n + 1)]


def precisao_media(relevantes: Sequence[bool]) -> float:
    """Context Precision da RAGAS: Σ P@k·rel_k / nº de relevantes; 0 se nenhum."""
    acertos, soma = 0, 0.0
    for k, rel in enumerate(relevantes, start=1):
        if rel:
            acertos += 1
            soma += acertos / k
    return soma / acertos if acertos else 0.0


def relevancia(rotulos: Sequence[str | None]) -> float | None:
    """Frases relevantes ou ambíguas / frases julgadas; None se nenhuma foi julgada."""
    julgados = [r for r in rotulos if r is not None]
    return sum(r != "no" for r in julgados) / len(julgados) if julgados else None


def _casos() -> dict[str, dict]:
    casos = {}
    for f in DATASETS:
        with open(f) as fh:
            d = yaml.safe_load(fh)
        for c in d["cases"] if isinstance(d, dict) else d:
            casos[c["id"]] = c
    return casos


# Rodapés que o SERVIDOR acrescenta à resposta: não são texto do modelo e não respondem à
# pergunta por desenho. Cortados pelos próprios textos do catálogo (todas as línguas).
_RODAPES = (
    "note_removed_unsupported",
    "note_follow_up",
    "caveat_header",
    "note_sources",
    "note_knowledge_mode",
    "note_undocumented_model_knowledge",
)


def _normal(texto: str) -> str:
    return " ".join(texto.split())


def sem_rodapes(resposta: str) -> str:
    """A resposta até ao primeiro rodapé do servidor (os artefactos guardam-na sem quebras)."""
    texto = _normal(resposta)
    cortes = [
        i
        for chave in _RODAPES
        for modelo in catalog._REPORT_MESSAGES.get(chave, catalog._MESSAGES.get(chave, {})).values()
        if len(inicio := _normal(modelo.split("{")[0])) >= 8 and (i := texto.find(inicio)) >= 0
    ]
    return texto[: min(cortes)].strip() if cortes else texto


def _pergunta(caso: dict) -> str:
    """Multi-turno: a resposta gravada é a do último turno, e a `standalone` é essa pergunta."""
    return caso.get("question") or caso["standalone"]


def _registos(ficheiros: Sequence[Path]) -> dict[str, dict]:
    return {r["id"]: r for f in ficheiros for r in json.load(open(f))}


def _excertos(r: dict) -> list[str]:
    """Os ids, pela ordem em que chegaram ao modelo, sem repetidos entre pesquisas."""
    vistos: list[str] = []
    for pesquisa in r.get("recuperados") or []:
        for e in pesquisa:
            if e["chunk_id"] not in vistos:
                vistos.append(e["chunk_id"])
    return vistos


async def _textos(ids: set[str]) -> dict[str, str]:
    cliente, lista, saida = get_client(), sorted(ids), {}
    for i in range(0, len(lista), 100):
        for p in await cliente.retrieve(COLECCAO, lista[i : i + 100], with_payload=True):
            saida[str(p.id)] = p.payload["text"]
    return saida


async def contexto(casos: dict[str, dict], limite: asyncio.Semaphore) -> dict:
    regs = {c: _registos(fs) for c, fs in CONDICOES.items()}
    ids_caso = {
        i: {c: _excertos(regs[c][i]) for c in regs if i in regs[c]}
        for i, caso in casos.items()
        if caso["type"] in INTERPRETATIVAS
    }
    texto = await _textos({e for por in ids_caso.values() for lst in por.values() for e in lst})

    async def julgar(i: str) -> tuple[str, dict[str, bool | None]]:
        unicos = sorted({e for lst in ids_caso[i].values() for e in lst if e in texto})
        if not unicos:
            return i, {}
        async with limite:
            rot = await _rotular(
                PROMPT_CONTEXTO.format(
                    question=_pergunta(casos[i]), excerpts=_numerados([texto[e] for e in unicos])
                ),
                len(unicos),
            )
        return i, {e: (None if r is None else r == "yes") for e, r in zip(unicos, rot, strict=True)}

    rotulos = dict(await asyncio.gather(*(julgar(i) for i in ids_caso)))
    por_condicao: dict[str, dict[str, float]] = {c: {} for c in CONDICOES}
    for i, por in ids_caso.items():
        for c, lista in por.items():
            rel = [rotulos[i].get(e) for e in lista]
            if lista and None not in rel:
                por_condicao[c][i] = precisao_media(rel)
    return {"rotulos": rotulos, "por_caso": por_condicao}


async def resposta(casos: dict[str, dict], limite: asyncio.Semaphore) -> dict:
    regs = _registos(SISTEMA)

    async def julgar(i: str) -> tuple[str, dict]:
        frases = _split_sentences(sem_rodapes(regs[i].get("resposta") or ""))
        if not frases:
            return i, {}
        async with limite:
            rot = await _rotular(
                PROMPT_RELEVANCIA.format(
                    question=_pergunta(casos[i]), sentences=_numerados(frases)
                ),
                len(frases),
            )
        return i, {
            "tipo": casos[i]["type"],
            "frases": len(frases),
            "rotulos": rot,
            "relevancia": relevancia(rot),
        }

    return dict(await asyncio.gather(*(julgar(i) for i in regs if i in casos)))


def _media(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs) if xs else float("nan")


def resumo(cp: dict, ar: dict) -> dict:
    pc = cp["por_caso"]
    degraus = {}
    for b, t in (("C0", "C1"), ("C1", "C2"), ("C2", "C3")):
        ids = sorted(set(pc[b]) & set(pc[t]))
        d, lo, hi = bootstrap_diferenca([(pc[b][i], pc[t][i]) for i in ids])
        degraus[f"{b}->{t}"] = {"n": len(ids), "diferenca": d, "ic95": [lo, hi]}
    por_tipo: dict[str, list[float]] = {}
    for v in ar.values():
        if v and v["relevancia"] is not None:
            por_tipo.setdefault(v["tipo"], []).append(v["relevancia"])
    return {
        "context_precision": {
            c: {"n": len(v), "media": _media(list(v.values()))} for c, v in pc.items()
        },
        "context_precision_degraus": degraus,
        "answer_relevancy_por_tipo": {
            t: {"n": len(v), "media": _media(v)} for t, v in sorted(por_tipo.items())
        },
        "answer_relevancy_todas": _media([x for v in por_tipo.values() for x in v]),
    }


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--saida", required=True)
    ap.add_argument("--paralelo", type=int, default=4)
    a = ap.parse_args()
    casos, limite = _casos(), asyncio.Semaphore(a.paralelo)
    cp, ar = await asyncio.gather(contexto(casos, limite), resposta(casos, limite))
    out = {
        "versao": VERSAO,
        "resumo": resumo(cp, ar),
        "context_precision": cp,
        "answer_relevancy": ar,
    }
    Path(a.saida).write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(json.dumps(out["resumo"], indent=1))


if __name__ == "__main__":
    asyncio.run(main())

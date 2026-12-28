"""H3 — what document retrieval adds to the answer: a no-retrieval baseline.

The supervisor's revision adds a configuration without document retrieval, to
compare answer correctness on the same documentary questions. Faithfulness to
retrieved excerpts cannot serve here (the baseline receives none), so both
conditions are scored against the GOLD excerpts of each question:

1. Once per question, a judge lists the distinct key points the gold excerpts
   make that answer the question. The list is shared by every condition, so all
   answers are measured against the same reference.
2. For each answer, the judge marks each key point as covered, not covered or
   contradicted. Coverage = covered / key points; contradictions are counted.

The baseline is the existing closed-book arm (`evals/arms/closed_book.py`, the
H1 floor): the model alone, no tools, so no code of the delivered system
changes. The retrieval condition is the delivered system (`completo_final`,
1a5247d), whose answers were already run three times per case.

Run from a checkout of the system under test (1a5247d), with the stack's .env:

    cd <worktree> && python /path/to/evals/h3_sem_recuperacao.py --out h3_base.json
"""

import argparse
import asyncio
import json
import os
import statistics
import sys
from pathlib import Path

from pydantic import BaseModel, Field

sys.path.insert(0, os.getcwd())  # the worktree's src/evals, not this file's checkout

AQUI = Path(__file__).resolve().parent
CONDICOES = AQUI / "runs" / "fase7" / "condicoes"
JUIZ = "h3_gold_coverage_judge:1.0.0"


class PontosChave(BaseModel):
    points: list[str] = Field(
        description="Distinct key points from the excerpts that answer the question, "
        "one short English sentence each, specific to the country (no generic statements)."
    )


class Marca(BaseModel):
    point: int = Field(description="Index of the key point, starting at 0.")
    label: str = Field(description="covered | not_covered | contradicted")


class Cobertura(BaseModel):
    marks: list[Marca]


PROMPT_PONTOS = """You are building the reference for grading answers to a question about a country.
The excerpts below are the passages of a World Bank Country Climate and Development Report that
answer the question. List the distinct key points they make that answer it: specific facts,
obstacles, figures, policies or recommendations for this country. Merge duplicates. Leave out
background that does not answer the question and generic statements true of any country.
At most 10 points.

Question: {question}

Excerpts:
{excerpts}"""

PROMPT_COBERTURA = """You are grading an answer against reference key points.
For EACH key point, decide:
- covered: the answer states this point, in any wording or language (paraphrase counts;
  a vaguer version that keeps the substance counts);
- not_covered: the answer does not state it;
- contradicted: the answer states something incompatible with it.
Judge only the key points; ignore anything else the answer says.

Question: {question}

Key points:
{points}

Answer:
{answer}"""


def ler_casos(ds: str, ids: set[str]) -> dict[str, dict]:
    import yaml

    casos = yaml.safe_load((AQUI / f"{ds}_dataset.yaml").read_text())["cases"]
    return {c["id"]: c for c in casos if c["id"] in ids and c.get("gold_chunks")}


def respostas_do_sistema(
    ds: str, ids: set[str], ficheiro: Path | None = None
) -> dict[str, list[str]]:
    """The delivered system's answers (three runs per case)."""
    saida: dict[str, list[str]] = {}
    ficheiro = ficheiro or CONDICOES / "completo_final" / f"{ds}.json"
    for r in json.loads(ficheiro.read_text()):
        if r["id"] in ids and r.get("resposta") and not r.get("erro"):
            saida.setdefault(r["id"], []).append(r["resposta"])
    return saida


async def pontos_chave(caso: dict) -> list[str]:
    from evals.juiz_fundamentacao import _textos_dos_excertos
    from src.tools import llm

    textos = await _textos_dos_excertos(caso["gold_chunks"])
    excertos = "\n\n".join(f"[{i + 1}] {t}" for i, t in enumerate(textos.values()) if t)
    r = await llm.complete(
        PROMPT_PONTOS.format(question=caso["question"], excerpts=excertos),
        response_model=PontosChave,
        prompt_version=JUIZ,
    )
    return r.parsed.points


async def cobrir(caso: dict, pontos: list[str], resposta: str) -> dict:
    from src.tools import llm

    lista = "\n".join(f"{i}. {p}" for i, p in enumerate(pontos))
    r = await llm.complete(
        PROMPT_COBERTURA.format(question=caso["question"], points=lista, answer=resposta),
        response_model=Cobertura,
        prompt_version=JUIZ,
    )
    rotulos = {m.point: m.label for m in r.parsed.marks if 0 <= m.point < len(pontos)}
    cobertos = sum(1 for i in range(len(pontos)) if rotulos.get(i) == "covered")
    contraditos = sum(1 for i in range(len(pontos)) if rotulos.get(i) == "contradicted")
    return {
        "cobertura": cobertos / len(pontos) if pontos else None,
        "contradicoes": contraditos,
        "rotulos": [rotulos.get(i, "not_covered") for i in range(len(pontos))],
    }


async def correr(
    repeat: int,
    so: set[str] | None = None,
    dataset: str | None = None,
    sistema_json: Path | None = None,
) -> dict:
    import yaml

    from evals.arms import closed_book

    subs = yaml.safe_load((AQUI / "subconjuntos_fase7.yaml").read_text())
    linhas = []
    for ds in [dataset] if dataset else ("retido1", "retido2"):
        if dataset:
            casos_ds = yaml.safe_load((AQUI / f"{ds}_dataset.yaml").read_text())["cases"]
            ids = {c["id"] for c in casos_ds if c["type"] == "interpretive"}
        else:
            ids = set(subs["interpretativas_H3_H2a"][ds])
        if so:
            ids &= so
        casos = ler_casos(ds, ids)
        sistema = respostas_do_sistema(ds, set(casos), sistema_json)
        for cid, caso in sorted(casos.items()):
            pontos = await pontos_chave(caso)
            sem = []
            for _ in range(repeat):
                obs = await closed_book.responder(caso)
                if obs.resposta:
                    sem.append(obs.resposta)
            for condicao, respostas in (
                ("sem_recuperacao", sem),
                ("sistema", sistema.get(cid, [])),
            ):
                for k, resposta in enumerate(respostas):
                    nota = await cobrir(caso, pontos, resposta)
                    linhas.append(
                        {
                            "caso": cid,
                            "condicao": condicao,
                            "corrida": k,
                            "resposta": resposta,
                            **nota,
                        }
                    )
            print(
                f"{cid:8} pontos={len(pontos)} sem={len(sem)} sistema={len(sistema.get(cid, []))}",
                flush=True,
            )
            linhas.append({"caso": cid, "condicao": "_pontos", "pontos": pontos})
    return {"linhas": linhas, "resumo": resumir(linhas)}


def por_caso(linhas: list[dict], condicao: str, campo: str) -> dict[str, float]:
    """Each case's mean over its runs: the case is the unit, as in Fase 7."""
    acc: dict[str, list[float]] = {}
    for x in linhas:
        if x["condicao"] == condicao and x.get(campo) is not None:
            acc.setdefault(x["caso"], []).append(float(x[campo]))
    return {c: statistics.mean(v) for c, v in acc.items()}


def resumir(linhas: list[dict]) -> dict:
    import random

    sem = por_caso(linhas, "sem_recuperacao", "cobertura")
    com = por_caso(linhas, "sistema", "cobertura")
    comuns = sorted(set(sem) & set(com))
    deltas = [com[c] - sem[c] for c in comuns]
    rng = random.Random(20261201)  # noqa: S311 — bootstrap, not cryptography
    boot = (
        sorted(statistics.mean(rng.choice(deltas) for _ in deltas) for _ in range(10_000))
        if deltas
        else []
    )
    contr_sem = por_caso(linhas, "sem_recuperacao", "contradicoes")
    contr_com = por_caso(linhas, "sistema", "contradicoes")
    return {
        "n_casos": len(comuns),
        "cobertura_sem_recuperacao": statistics.mean(sem[c] for c in comuns) if comuns else None,
        "cobertura_sistema": statistics.mean(com[c] for c in comuns) if comuns else None,
        "delta": statistics.mean(deltas) if deltas else None,
        "ic95": [boot[249], boot[9749]] if boot else None,
        "contradicoes_por_resposta_sem": statistics.mean(contr_sem[c] for c in comuns)
        if comuns
        else None,
        "contradicoes_por_resposta_sistema": statistics.mean(contr_com[c] for c in comuns)
        if comuns
        else None,
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--out", required=True)
    p.add_argument("--ids", help="comma-separated case ids (default: the whole subset)")
    p.add_argument("--repeat", type=int, default=3, help="closed-book runs per case (system has 3)")
    p.add_argument("--dataset", help="one dataset by name, e.g. teste (default: held-out 1 and 2)")
    p.add_argument("--sistema", type=Path, help="run_full output with the system's answers")
    args = p.parse_args()
    if bool(args.dataset) != bool(args.sistema):
        p.error("--dataset and --sistema go together")
    so = set(args.ids.split(",")) if args.ids else None
    resultado = asyncio.run(correr(args.repeat, so, args.dataset, args.sistema))
    Path(args.out).write_text(json.dumps(resultado, ensure_ascii=False, indent=2))
    print(json.dumps(resultado["resumo"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

"""O reranker deve ver o CONTEXTO do excerto, como o embedding já vê? (ADR 342)

Medição emparelhada, no método da ADR 168: as mesmas perguntas, os mesmos
candidatos, os mesmos chunks-ouro — só muda o que o reranker pontua:

  texto           só o `text` do excerto (o comportamento até aqui)
  contexto+texto  a frase de contexto da ingestão (ADR 52) e depois o excerto —
                  exactamente o `embedding_text` que o estágio 1 já embebe

A pergunta é pontuada em inglês, como em produção (ADR 168), e a tradução é
feita uma vez e reutilizada nas duas condições. Dois eixos:

  ORDEM   Recall@10/@3 e MRR contra o conjunto-ouro.
  ESCALA  o pior top-1 das dez perguntas COM resposta contra o melhor das três
          de Knowledge Mode. Se separar, o limiar `low_context` recalibra-se
          entre os dois.

O T-04 (2.ª volta, "porque é que o desemprego da África do Sul é tão alto")
é impresso à parte, sem entrar na calibração: é o caso que motivou a medição.
"""

import asyncio
import json
import logging
import pathlib
import statistics

import yaml

from src.agents import context_rag
from src.api.logging_config import configure_logging
from src.tools import qdrant, reranker

DATASET = pathlib.Path("evals/golden_dataset.yaml")
SAIDA = pathlib.Path("evals/rerank_context_results.json")
SEM_RESPOSTA = ("K-01", "K-02", "K-03")
SUBCONSULTAS = {
    "I-10": [
        "Que medidas o Brasil tem para travar a perda de floresta?",
        "Que medidas o Vietname tem para travar a perda de floresta?",
    ]
}
EXTRA = {"T-04": "Porque é que a taxa de desemprego da África do Sul está tão alta?"}
STAGE1 = 10
CONDICOES = ("texto", "contexto+texto")

logger = logging.getLogger(__name__)


def _o_que_pontuar(bruto: dict, condicao: str) -> str:
    texto = bruto.get("text", "")
    if condicao == "texto":
        return texto
    return f"{bruto['context']}\n\n{texto}" if bruto.get("context") else texto


def metricas(posicoes: list[list[int]]) -> dict:
    r10 = r3 = mrr = 0.0
    for pos in posicoes:
        if not pos:
            continue
        r10 += len([p for p in pos if p <= 10]) / len(pos)
        r3 += len([p for p in pos if p <= 3]) / len(pos)
        mrr += 1 / min(pos)
    n = len(posicoes)
    return {
        "recall_at_10": round(r10 / n, 3),
        "recall_at_3": round(r3 / n, 3),
        "mrr": round(mrr / n, 3),
    }


async def _medir(consultas: list[str], ouro: set[str]) -> dict:
    traduzidas = [await context_rag.in_english(c) for c in consultas]
    candidatos: list[tuple[int, dict]] = []
    vistos: set[str] = set()
    for indice, consulta in enumerate(consultas):
        for bruto in await qdrant.search_corpus(
            await context_rag.in_english(consulta), top_k=STAGE1, hybrid=True
        ):
            if bruto["chunk_id"] in vistos:
                continue
            vistos.add(bruto["chunk_id"])
            candidatos.append((indice, bruto))
    entrada: dict = {"translated": traduzidas}
    for condicao in CONDICOES:
        pontuacoes = [
            (await reranker.score(traduzidas[i], [_o_que_pontuar(b, condicao)]))[0]
            for i, b in candidatos
        ]
        ordenado = sorted(zip(candidatos, pontuacoes, strict=True), key=lambda t: -t[1])
        escala = sorted(pontuacoes, reverse=True)
        entrada[condicao] = {
            "gold_positions": [
                i + 1 for i, ((_, b), _) in enumerate(ordenado) if b["chunk_id"] in ouro
            ],
            "top1": round(escala[0], 4),
            "top1_context": (ordenado[0][0][1].get("context") or "")[:160],
            "median": round(statistics.median(escala), 4),
        }
    return entrada


async def main() -> None:
    configure_logging()
    casos = {c["id"]: c for c in yaml.safe_load(DATASET.read_text())["cases"]}
    interpretativas = [f"I-{i:02d}" for i in range(1, 11)]

    resultados: dict[str, dict] = {}
    for ident in [*interpretativas, *SEM_RESPOSTA]:
        caso = casos[ident]
        consultas = SUBCONSULTAS.get(ident) or [caso["question"]]
        resultados[ident] = await _medir(consultas, set(caso.get("gold_chunks") or []))
        r = resultados[ident]
        print(
            f"{ident}: texto top1={r['texto']['top1']:.3f} pos={r['texto']['gold_positions']} | "
            f"contexto+texto top1={r['contexto+texto']['top1']:.3f} "
            f"pos={r['contexto+texto']['gold_positions']}",
            flush=True,
        )
    for ident, pergunta in EXTRA.items():
        resultados[ident] = await _medir([pergunta], set())
        r = resultados[ident]
        print(
            f"{ident} (fora da calibração): texto top1={r['texto']['top1']:.3f} "
            f"[{r['texto']['top1_context'][:70]}] | contexto+texto "
            f"top1={r['contexto+texto']['top1']:.3f} [{r['contexto+texto']['top1_context'][:70]}]"
        )

    print("\n=== ORDEM (interpretativas, contra o conjunto-ouro)")
    for condicao in CONDICOES:
        m = metricas([resultados[i][condicao]["gold_positions"] for i in interpretativas])
        print(f"  {condicao:15} {m}")

    print("\n=== ESCALA (top-1: separa as 10 com resposta das 3 sem?)")
    for condicao in CONDICOES:
        com = min(resultados[i][condicao]["top1"] for i in interpretativas)
        sem = max(resultados[k][condicao]["top1"] for k in SEM_RESPOSTA)
        meio = (com + sem) / 2
        print(
            f"  {condicao:15} pior COM={com:.3f}  melhor SEM={sem:.3f}  "
            + (f"SEPARA — limiar a meio: {meio:.3f}" if com > sem else "não separa")
        )

    SAIDA.write_text(json.dumps(resultados, indent=2, ensure_ascii=False) + "\n")
    print(f"\nescrito em {SAIDA}")


if __name__ == "__main__":
    asyncio.run(main())

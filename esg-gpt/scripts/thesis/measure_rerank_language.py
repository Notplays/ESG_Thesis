"""A língua da pergunta muda a ORDEM do reranker, ou só a escala? (ADR 166/167)

Medição emparelhada: as mesmas perguntas, os mesmos chunks-ouro, os mesmos
candidatos — só a língua da pergunta usada para PONTUAR muda. Duas condições:

  original    a pergunta como o utilizador a faria
  traduzida   a mesma pergunta em inglês, a língua do corpus

Dois eixos, porque decidem coisas diferentes (pedido do utilizador):

  ORDEM   Recall@10/@3 e MRR contra o conjunto-ouro. Decide se a tradução
          melhora o que chega ao modelo.
  ESCALA  separação entre as dez perguntas COM resposta no corpus e as três
          de Knowledge Mode. Decide se um limiar absoluto (`low_context`,
          ADR 158) é defensável — e só se a separação existir.

A tradução é feita pelo LLM e não à mão: reescrever as perguntas eu mesmo
melhorá-las-ia sem querer, e a comparação deixaria de ser emparelhada. É também
o que a implementação faria, se a decisão for implementar.

A RECUPERAÇÃO usa sempre a pergunta original nas duas condições — o que se
compara é o estágio 2. Mudar as duas ao mesmo tempo mediria duas variáveis.
"""

import asyncio
import json
import logging
import pathlib
import statistics

import yaml
from pydantic import BaseModel

from src.api.logging_config import configure_logging
from src.tools import llm, qdrant, reranker

DATASET = pathlib.Path("evals/golden_dataset.yaml")
SAIDA = pathlib.Path("evals/rerank_language_results.json")

# As perguntas de Knowledge Mode: o corpus NÃO as responde, e é contra elas que
# se mede se uma pontuação alta significa cobertura.
SEM_RESPOSTA = ("K-01", "K-02", "K-03")
# A I-10 é sobre dois países e precisa de uma consulta por país (ADR 161).
SUBCONSULTAS = {
    "I-10": [
        "Que medidas o Brasil tem para travar a perda de floresta?",
        "Que medidas o Vietname tem para travar a perda de floresta?",
    ]
}
STAGE1 = 10

logger = logging.getLogger(__name__)


class Traducao(BaseModel):
    english: str


async def traduzir(pergunta: str) -> str:
    """A pergunta em inglês, sem a melhorar.

    O pedido é explícito quanto a isso: uma tradução que acrescente termos
    técnicos ("drivers", "barriers") mediria uma pergunta diferente, e foi
    medido que esses termos valem mais 0.3 de pontuação (ADR 166)."""
    completion = await llm.complete(
        "Translate this question into English. Translate literally: keep the same "
        "specificity and the same words, add no technical terms the original does not "
        "have, and do not rephrase it into a better question.\n\n"
        f"Question: {pergunta}",
        response_model=Traducao,
        prompt_version="adhoc:rerank-language",
    )
    return completion.parsed.english.strip()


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


async def main() -> None:
    configure_logging()
    casos = {c["id"]: c for c in yaml.safe_load(DATASET.read_text())["cases"]}
    interpretativas = [f"I-{i:02d}" for i in range(1, 11)]

    resultados: dict[str, dict] = {}
    for ident in [*interpretativas, *SEM_RESPOSTA]:
        caso = casos[ident]
        consultas = SUBCONSULTAS.get(ident) or [caso["question"]]
        traduzidas = [await traduzir(c) for c in consultas]

        # Candidatos: recuperados UMA vez, com a pergunta original, e pontuados
        # duas. O estágio 1 é a mesma variável nas duas condições.
        candidatos: list[tuple[int, dict]] = []
        vistos: set[str] = set()
        for indice, consulta in enumerate(consultas):
            for bruto in await qdrant.search_corpus(consulta, top_k=STAGE1, hybrid=True):
                if bruto["chunk_id"] in vistos:
                    continue
                vistos.add(bruto["chunk_id"])
                candidatos.append((indice, bruto))

        ouro = set(caso.get("gold_chunks") or [])
        entrada: dict = {"question": caso["question"], "translated": traduzidas}
        for condicao, perguntas in (("original", consultas), ("translated", traduzidas)):
            pontuacoes = []
            for indice, bruto in candidatos:
                pontuacoes.append(
                    (await reranker.score(perguntas[indice], [bruto.get("text", "")]))[0]
                )
            ordenado = sorted(zip(candidatos, pontuacoes, strict=True), key=lambda t: -t[1])
            posicoes = [
                i + 1 for i, ((_, bruto), _) in enumerate(ordenado) if bruto["chunk_id"] in ouro
            ]
            escala = sorted(pontuacoes, reverse=True)
            entrada[condicao] = {
                "gold_positions": posicoes,
                "top1": round(escala[0], 4),
                "top3_mean": round(statistics.mean(escala[:3]), 4),
                "median": round(statistics.median(escala), 4),
                "margin": round(escala[0] - statistics.median(escala), 4),
            }
        resultados[ident] = entrada
        print(
            f"{ident}: original top1={entrada['original']['top1']:.3f} "
            f"pos={entrada['original']['gold_positions']} | "
            f"traduzida top1={entrada['translated']['top1']:.3f} "
            f"pos={entrada['translated']['gold_positions']}",
            flush=True,
        )

    print("\n=== ORDEM (só as interpretativas, contra o conjunto-ouro)")
    for condicao in ("original", "translated"):
        m = metricas([resultados[i][condicao]["gold_positions"] for i in interpretativas])
        print(f"  {condicao:11} {m}")

    print("\n=== ESCALA (separa as 10 com resposta das 3 sem?)")
    for condicao in ("original", "translated"):
        print(f"  {condicao}:")
        for eixo in ("top1", "top3_mean", "median", "margin"):
            com = min(resultados[i][condicao][eixo] for i in interpretativas)
            sem = max(resultados[k][condicao][eixo] for k in SEM_RESPOSTA)
            print(
                f"    {eixo:10} pior COM={com:.3f}  melhor SEM={sem:.3f}  "
                f"{'SEPARA' if com > sem else 'não separa'}"
            )

    SAIDA.write_text(json.dumps(resultados, indent=2, ensure_ascii=False) + "\n")
    print(f"\nescrito em {SAIDA}")


if __name__ == "__main__":
    asyncio.run(main())

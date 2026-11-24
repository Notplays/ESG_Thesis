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
import os
import pathlib
import statistics
import time

import yaml

from evals import metricas_recuperacao
from src.agents import context_rag
from src.api.logging_config import configure_logging
from src.tools import qdrant, reranker

# Por omissão o conjunto de desenvolvimento, com as listas escritas abaixo. Com
# DATASET=evals/retido1_dataset.yaml as listas DERIVAM-SE do ficheiro (ADR 364):
# com ouro → ordem; knowledge_mode → sem resposta; grounded sem ouro → escala.
DATASET = pathlib.Path(os.environ.get("DATASET", "evals/golden_dataset.yaml"))
DESENVOLVIMENTO = DATASET.name == "golden_dataset.yaml"
SAIDA = pathlib.Path(os.environ.get("SAIDA", "evals/rerank_context_results.json"))
SEM_RESPOSTA = ("K-01", "K-03", "K-04", "K-05", "K-06")
# O K-02 TEM resposta no corpus — o CCDR de Angola discute política ambiental e
# governança, e o golden dataset espera-o `grounded` (ADR 182). Até 2026-11-23
# estava em SEM_RESPOSTA e era ele a "melhor pergunta sem resposta" que fixava o
# limiar (ADR 344). Não tem chunks-ouro: entra na ESCALA, não na ORDEM.
COM_RESPOSTA_SEM_OURO = ("K-02",)
# A coleção a medir: por omissão o alias de produção; uma versão nova mede-se
# ANTES de publicar (COLLECTION=esg_corpus_v4).
COLLECTION = os.environ.get("COLLECTION") or None
# O filtro de país que a PRODUÇÃO aplica: o modelo passa `countries` à pesquisa
# (ADR 342). Sem ele, com 12 documentos, os de outros países ocupavam o top-10
# — medido na v4, Recall@10 0.947 -> 0.743. As transversais (I-08, I-09) ficam
# sem filtro, como em produção; o K-01 (Espanha) não tem documento e devolve
# zero candidatos, que é o caminho real do Knowledge Mode.
FILTRO_PAIS = os.environ.get("FILTRO_PAIS", "true").lower() in {"1", "true", "yes"}
PAISES_DE = {
    "I-08": [None],
    "I-09": [None],
    "I-10": [["BRA"], ["VNM"]],
    "K-01": [["ESP"]],
    "K-03": [["CPV"]],
    "K-04": [["ETH"]],
    "K-05": [["ZAF"]],
    "K-06": [["POL"]],
    # Conjunto retido: sem documento no corpus — zero candidatos, como em produção.
    "HK-01": [["NOR"]],
    "HK-02": [["KEN"]],
    # Retido 2 (ADR 367): sem documento no corpus.
    "HK2-01": [["ISL"]],
    "HK2-02": [["JPN"]],
}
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
_TEMPOS: dict[str, list[float]] = {}


def _o_que_pontuar(bruto: dict, condicao: str) -> str:
    texto = bruto.get("text", "")
    if condicao == "texto":
        return texto
    return f"{bruto['context']}\n\n{texto}" if bruto.get("context") else texto


def _paises_do_caso(ident: str, caso: dict, manifesto: dict) -> list[list[str] | None]:
    """O filtro de país de cada sub-consulta, como a produção o passaria."""
    if ident in PAISES_DE:
        return PAISES_DE[ident]
    paises = sorted(
        {p for d in caso.get("expected_documents") or [] for p in manifesto.get(d, [])} - {"multi"}
    )
    if not DESENVOLVIMENTO and len(paises) > 1:
        # Uma pesquisa por país, com a mesma pergunta — o que a produção faz
        # (ADRs 161, 351). O I-10 do desenvolvimento mantém as suas subconsultas.
        return [[p] for p in paises]
    return [paises or None]


async def _medir(
    consultas: list[str], ouro: set[str], paises: list[list[str] | None] | None = None
) -> dict:
    traduzidas = [await context_rag.in_english(c) for c in consultas]
    candidatos: list[tuple[int, dict]] = []
    vistos: set[str] = set()
    for indice, consulta in enumerate(consultas):
        filtro = (paises or [None] * len(consultas))[indice] if FILTRO_PAIS else None
        traduzida = await context_rag.in_english(consulta)
        brutos = await qdrant.search_corpus(
            traduzida,
            top_k=STAGE1,
            hybrid=True,
            countries=filtro,
            **({"collection": COLLECTION} if COLLECTION else {}),
        )
        if FILTRO_PAIS and not filtro:
            # Sem país, a produção pesquisa também os documentos de vários
            # países à parte (ADR 366) — a medição faz o mesmo.
            brutos += await qdrant.search_corpus(
                traduzida,
                top_k=STAGE1,
                hybrid=True,
                countries=["multi"],
                **({"collection": COLLECTION} if COLLECTION else {}),
            )
        for bruto in brutos:
            if bruto["chunk_id"] in vistos:
                continue
            vistos.add(bruto["chunk_id"])
            candidatos.append((indice, bruto))
    entrada: dict = {"translated": traduzidas}
    for condicao in CONDICOES:
        inicio = time.perf_counter()
        pontuacoes = []
        for i in range(len(consultas)):
            dos = [(j, b) for j, (q, b) in enumerate(candidatos) if q == i]
            notas = await reranker.score(
                traduzidas[i], [_o_que_pontuar(b, condicao) for _, b in dos]
            )
            pontuacoes.extend(notas)
        # A latência de PRODUÇÃO: um lote por pesquisa, como o `retrieve` faz.
        _TEMPOS.setdefault(condicao, []).append(time.perf_counter() - inicio)
        ordenado = sorted(zip(candidatos, pontuacoes, strict=True), key=lambda t: -t[1])
        escala = sorted(pontuacoes, reverse=True) or [0.0]
        entrada[condicao] = {
            "gold_positions": [
                i + 1 for i, ((_, b), _) in enumerate(ordenado) if b["chunk_id"] in ouro
            ],
            "top1": round(escala[0], 4),
            "top1_context": (ordenado[0][0][1].get("context") or "")[:160] if ordenado else "",
            "median": round(statistics.median(escala), 4),
        }
    return entrada


async def main() -> None:
    configure_logging()
    casos = {c["id"]: c for c in yaml.safe_load(DATASET.read_text())["cases"]}
    manifesto = {
        d["file"]: d["countries"]
        for d in yaml.safe_load(pathlib.Path("data/corpus/manifest.yaml").read_text())["documents"]
    }
    global SEM_RESPOSTA, COM_RESPOSTA_SEM_OURO
    interpretativas = [f"I-{i:02d}" for i in range(1, 11)]
    if not DESENVOLVIMENTO:
        interpretativas = [i for i, c in casos.items() if c.get("gold_chunks")]
        SEM_RESPOSTA = tuple(
            i for i, c in casos.items() if c.get("expected_regime") == "knowledge_mode"
        )
        COM_RESPOSTA_SEM_OURO = tuple(
            i
            for i, c in casos.items()
            if c.get("expected_regime") == "grounded" and not c.get("gold_chunks")
        )

    resultados: dict[str, dict] = {}
    for ident in [*interpretativas, *COM_RESPOSTA_SEM_OURO, *SEM_RESPOSTA]:
        caso = casos[ident]
        paises_do_caso = _paises_do_caso(ident, caso, manifesto)
        consultas = SUBCONSULTAS.get(ident) or [caso["question"]] * len(paises_do_caso)
        resultados[ident] = await _medir(
            consultas, set(caso.get("gold_chunks") or []), paises_do_caso
        )
        resultados[ident]["gold_total"] = len(set(caso.get("gold_chunks") or []))
        r = resultados[ident]
        print(
            f"{ident}: texto top1={r['texto']['top1']:.3f} pos={r['texto']['gold_positions']} | "
            f"contexto+texto top1={r['contexto+texto']['top1']:.3f} "
            f"pos={r['contexto+texto']['gold_positions']}",
            flush=True,
        )
    for ident, pergunta in (EXTRA if DESENVOLVIMENTO else {}).items():
        resultados[ident] = await _medir([pergunta], set(), [["ZAF"]])
        r = resultados[ident]
        print(
            f"{ident} (fora da calibração): texto top1={r['texto']['top1']:.3f} "
            f"[{r['texto']['top1_context'][:70]}] | contexto+texto "
            f"top1={r['contexto+texto']['top1']:.3f} [{r['contexto+texto']['top1_context'][:70]}]"
        )

    print("\n=== ORDEM (interpretativas, contra o conjunto-ouro)")
    for condicao in CONDICOES:
        m = metricas_recuperacao.todas(
            [
                (resultados[i][condicao]["gold_positions"], resultados[i]["gold_total"])
                for i in interpretativas
            ]
        )
        print(f"  {condicao:15} {m}")

    print("\n=== ESCALA (top-1: separa as 10 com resposta das 3 sem?)")
    for condicao in CONDICOES:
        com = min(
            resultados[i][condicao]["top1"] for i in [*interpretativas, *COM_RESPOSTA_SEM_OURO]
        )
        sem = max(resultados[k][condicao]["top1"] for k in SEM_RESPOSTA)
        meio = (com + sem) / 2
        print(
            f"  {condicao:15} pior COM={com:.3f}  melhor SEM={sem:.3f}  "
            + (f"SEPARA — limiar a meio: {meio:.3f}" if com > sem else "não separa")
        )

    print(f"\n=== MODELO {os.environ.get('RERANK_MODEL', reranker.DEFAULT_MODEL)}")
    for condicao, tempos in _TEMPOS.items():
        print(
            f"  latência por pesquisa ({condicao}): "
            f"mediana {statistics.median(tempos):.2f}s, máx {max(tempos):.2f}s"
        )
    SAIDA.write_text(json.dumps(resultados, indent=2, ensure_ascii=False) + "\n")
    print(f"\nescrito em {SAIDA}")


if __name__ == "__main__":
    asyncio.run(main())

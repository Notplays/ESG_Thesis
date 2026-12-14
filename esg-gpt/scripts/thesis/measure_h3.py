"""A recuperação de UMA condição da H3, contra os chunks-ouro (ADR 383).

Porquê um medidor à parte do `run_full`: o arnês só vê os excertos que chegam ao
modelo (3 com reranker, 5 sem), e o Recall@10 precisa do top-10. Aqui chama-se
o MESMO `context_rag.retrieve` de produção, que lê os interruptores da condição
do ambiente, com a janela aberta a 10.

Uma condição por corrida, como no `run_full`:

    RETRIEVAL_MODE=dense RERANK_ENABLED=false uv run --env-file .env \\
        python -m scripts.thesis.measure_h3 --out evals/runs/h3_C0.json        # C0
    RETRIEVAL_MODE=dense                ... --out evals/runs/h3_C1.json  # C1
    (por omissão)                       ... --out evals/runs/h3_C2.json  # C2
    HYDE_ENABLED=true                   ... --out evals/runs/h3_C3.json  # C3

Regras, iguais nas quatro condições para a comparação ser justa:

- A pergunta é a do caso, traduzida para inglês pelo `retrieve`, como em
  produção.
- O filtro de país vem dos documentos esperados (manifesto). Com dois países,
  uma recuperação POR PAÍS, como o `search_esg_documents` (ADR 161); as listas
  intercalam-se por posição (1.º de cada país, depois 2.º, ...), porque as
  notas de pesquisas separadas não se comparam sem reranker.
- Sem reranker a produção pede 5 candidatos ao estágio 1; para o Recall@10 a
  medição pede 10 em TODAS as condições — a proposta define a baseline como
  "dense only, top-10" (§7.1).

Escreve uma lista de registos {id, posicoes_ouro, total_ouro, condicao}, que o
`evals.estatistica` lê com `--recuperacao C0=...`.
"""

import argparse
import asyncio
import json
import pathlib

import yaml

from src.agents import context_rag
from src.api.logging_config import configure_logging

JANELA = 10


def paises_do_caso(caso: dict, manifesto: dict[str, list[str]]) -> list[str]:
    """Os países dos documentos esperados; os documentos de vários países não
    filtram (a produção pesquisa-os sem país)."""
    return sorted(
        {p for d in caso.get("expected_documents") or [] for p in manifesto.get(d, [])} - {"multi"}
    )


def intercalar(listas: list[list[str]]) -> list[str]:
    """1.º de cada lista, depois o 2.º, ..., sem repetir."""
    saida: list[str] = []
    for posicao in range(max((len(x) for x in listas), default=0)):
        for lista in listas:
            if posicao < len(lista) and lista[posicao] not in saida:
                saida.append(lista[posicao])
    return saida


def posicoes(ranking: list[str], ouro: set[str], janela: int = JANELA) -> list[int]:
    return [i for i, cid in enumerate(ranking[:janela], start=1) if cid in ouro]


async def _ranking(pergunta: str, paises: list[str]) -> list[str]:
    alvos: list[list[str] | None] = [[p] for p in paises] or [None]
    listas = []
    for filtro in alvos:
        excertos, _ = await context_rag.retrieve(pergunta, countries=filtro, final_top_k=JANELA)
        listas.append([e.chunk_id for e in excertos])
    return intercalar(listas)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--datasets", default="evals/retido1_dataset.yaml,evals/retido2_dataset.yaml")
    ap.add_argument("--ids")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    configure_logging()
    # A janela de 10 também sem reranker (ver o cabeçalho).
    context_rag.STAGE1_TOP_K_WITHOUT_RERANK = JANELA

    manifesto = {
        d["file"]: d["countries"]
        for d in yaml.safe_load(pathlib.Path("data/corpus/manifest.yaml").read_text())["documents"]
    }
    filtro = set(args.ids.split(",")) if args.ids else None
    registos = []
    for caminho in args.datasets.split(","):
        for caso in yaml.safe_load(pathlib.Path(caminho).read_text())["cases"]:
            ouro = set(caso.get("gold_chunks") or [])
            if not ouro or (filtro and caso["id"] not in filtro):
                continue
            ranking = await _ranking(caso["question"], paises_do_caso(caso, manifesto))
            r = {
                "id": caso["id"],
                "posicoes_ouro": posicoes(ranking, ouro),
                "total_ouro": len(ouro),
                "condicao": context_rag.condition(),
            }
            registos.append(r)
            print(f"{r['id']:7s} ouro {r['posicoes_ouro']} de {r['total_ouro']}", flush=True)
    pathlib.Path(args.out).write_text(json.dumps(registos, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())

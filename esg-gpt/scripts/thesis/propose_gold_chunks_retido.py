"""Candidatos a chunks-ouro de um conjunto retido, pelo processo do ADR 364.

Para cada pergunta com `expected_documents` e regime `grounded`: duas fontes de
candidatos, denso top-12 e híbrido top-12, com o filtro do país do documento
esperado (uma pesquisa por país nas perguntas de dois países; `multi` para a
síntese). A ordem é a da PESQUISA, nunca a do reranker, e nada passa pelo
agente: o ouro não pode ser "o que o sistema já encontra".

Viés declarado: um excerto que nenhuma das duas pesquisas trouxe não pode ser
ouro.

    DATASET=evals/retido2_dataset.yaml SAIDA=<ficheiro.md> \\
        uv run --env-file .env python -m scripts.thesis.propose_gold_chunks_retido
"""

import asyncio
import json
import os
import pathlib

import yaml

from src.agents import context_rag
from src.api.logging_config import configure_logging
from src.tools import qdrant

DATASET = pathlib.Path(os.environ.get("DATASET", "evals/retido2_dataset.yaml"))
SAIDA = pathlib.Path(os.environ.get("SAIDA", "evals/gold_chunks_retido2_candidatos.json"))
COLLECTION = os.environ.get("COLLECTION", "esg_corpus_v4")
TOP_K = 12


async def _manifesto() -> dict[str, list[str]]:
    """documento -> países, lido do próprio índice."""
    paises: dict[str, set[str]] = {}
    offset = None
    cliente = qdrant.get_client()
    while True:
        pontos, offset = await cliente.scroll(
            COLLECTION, with_payload=["source_file", "countries"], limit=512, offset=offset
        )
        for p in pontos:
            paises.setdefault(p.payload["source_file"], set()).update(p.payload["countries"])
        if offset is None:
            return {d: sorted(c) for d, c in paises.items()}


async def main() -> None:
    configure_logging()
    manifesto = await _manifesto()
    casos = yaml.safe_load(DATASET.read_text())["cases"]
    saida = {}
    for caso in casos:
        documentos = caso.get("expected_documents") or []
        if caso.get("expected_regime") != "grounded" or not documentos:
            continue
        pergunta = await context_rag.in_english(caso["question"])
        filtros = sorted({p for d in documentos for p in manifesto.get(d, [])})
        candidatos: dict[str, dict] = {}
        for filtro in filtros:
            for fonte, hibrido in (("denso", False), ("hibrido", True)):
                brutos = await qdrant.search_corpus(
                    pergunta,
                    top_k=TOP_K,
                    hybrid=hibrido,
                    countries=[filtro],
                    collection=COLLECTION,
                )
                for posicao, b in enumerate(brutos, 1):
                    c = candidatos.setdefault(
                        b["chunk_id"],
                        {
                            "documento": b.get("source_file"),
                            "seccao": b.get("section_title"),
                            "texto": b.get("text", ""),
                            "fontes": [],
                        },
                    )
                    c["fontes"].append(f"{fonte}:{filtro}#{posicao}")
        saida[caso["id"]] = {
            "pergunta": caso["question"],
            "em_ingles": pergunta,
            "candidatos": candidatos,
        }
    SAIDA.write_text(json.dumps(saida, ensure_ascii=False, indent=1))
    print(f"escrito em {SAIDA}: {sum(len(v['candidatos']) for v in saida.values())} candidatos")


if __name__ == "__main__":
    asyncio.run(main())

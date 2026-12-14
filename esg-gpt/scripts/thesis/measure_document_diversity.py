"""O corte final a 3 colapsa num documento só? (ADR 182)

Porquê. Duas perguntas transversais do dataset — "what does inaction on climate
cost developing economies" e "que papel tem o setor privado no financiamento
climático" — têm chunks-ouro em DOIS documentos diferentes, e o arnês mostrou-as
a recuperar tudo do mesmo. O comentário do I-09 registava que a fase de
candidatos trazia seis documentos distintos; é o corte a 3 depois do rerank que
os colapsa.

A pergunta é se diversificar MELHORA ou PIORA o Recall@3, e não se parece bem.
Mede-se contra os chunks-ouro anotados à mão, sem um único LLM — só embeddings e
reranker — pelo que é barato e repetível.

A diversificação testada é a mais simples defensável: no corte final, no máximo
`CAP` excertos do mesmo documento, preenchendo o resto pela ordem do rerank. Só
se aplica quando a consulta NÃO tem filtro de país: com um país só, os excertos
vêm todos do seu relatório por construção e um limite por documento não faz
sentido.

Corre: uv run --env-file .env python -m scripts.thesis.measure_document_diversity
"""

import asyncio
import json
import pathlib

import yaml

from src.agents import context_rag
from src.api.logging_config import configure_logging

RAIZ = pathlib.Path(__file__).resolve().parents[2]
DATASET = RAIZ / "evals" / "golden_dataset.yaml"
SAIDA = RAIZ / "evals" / "document_diversity.json"
CAP = 2


def _com_limite_por_documento(excertos: list, corte: int, cap: int) -> list:
    """Os `corte` melhores, com no máximo `cap` por documento."""
    escolhidos: list = []
    por_documento: dict[str, int] = {}
    sobras: list = []
    for excerto in excertos:
        ficheiro = (excerto.metadata or {}).get("source_file") or ""
        if por_documento.get(ficheiro, 0) < cap:
            por_documento[ficheiro] = por_documento.get(ficheiro, 0) + 1
            escolhidos.append(excerto)
        else:
            sobras.append(excerto)
        if len(escolhidos) == corte:
            return escolhidos
    # Se o limite deixou o corte por preencher, completa-se pela ordem original:
    # menos excertos é pior do que menos diversidade.
    return (escolhidos + sobras)[:corte]


def _documentos(excertos: list) -> set[str]:
    return {
        (e.metadata or {}).get("source_file")
        for e in excertos
        if (e.metadata or {}).get("source_file")
    }


async def main() -> None:
    configure_logging()
    casos = [
        c
        for c in yaml.safe_load(DATASET.read_text())["cases"]
        if c.get("gold_chunks") and c.get("type") == "interpretive"
    ]
    print(f"{len(casos)} casos interpretativos com chunks-ouro\n")

    linhas = []
    for caso in casos:
        ouro = set(caso["gold_chunks"])
        # Sem filtro de país: é a condição em que o limite por documento se
        # aplica, e a que estes dois casos transversais exercitam.
        candidatos, _ = await context_rag.retrieve(
            caso["question"], final_top_k=context_rag.STAGE1_TOP_K_WITH_RERANK
        )
        base = candidatos[: context_rag.FINAL_TOP_K]
        com_cap = _com_limite_por_documento(candidatos, context_rag.FINAL_TOP_K, CAP)

        linha = {
            "id": caso["id"],
            "ouro": len(ouro),
            "recall_base": len(ouro & {e.chunk_id for e in base}) / len(ouro),
            "recall_cap": len(ouro & {e.chunk_id for e in com_cap}) / len(ouro),
            "docs_base": len(_documentos(base)),
            "docs_cap": len(_documentos(com_cap)),
        }
        linhas.append(linha)
        print(
            f"  {linha['id']:6s} Recall@3 {linha['recall_base']:.2f} -> {linha['recall_cap']:.2f}"
            f"   documentos {linha['docs_base']} -> {linha['docs_cap']}"
        )

    n = len(linhas)
    print(
        f"\nRecall@3 médio: {sum(x['recall_base'] for x in linhas) / n:.3f}"
        f" -> {sum(x['recall_cap'] for x in linhas) / n:.3f}"
    )
    print(
        f"documentos distintos (média): {sum(x['docs_base'] for x in linhas) / n:.2f}"
        f" -> {sum(x['docs_cap'] for x in linhas) / n:.2f}"
    )
    piorou = [x["id"] for x in linhas if x["recall_cap"] < x["recall_base"]]
    print(f"casos em que o Recall PIOROU: {piorou or 'nenhum'}")
    SAIDA.write_text(json.dumps(linhas, indent=2, ensure_ascii=False))
    print(f"escrito em {SAIDA}")


if __name__ == "__main__":
    asyncio.run(main())

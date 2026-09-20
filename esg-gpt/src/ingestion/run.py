"""Ponto de entrada da ingestão. Fase 4, proposta §5.7 estágio 0.

Corrido por `make ingest` como trabalho one-shot, NUNCA dentro do processo
de serviço. Encadeia os estágios de `pipeline.py`; a lógica está lá, aqui
fica só a linha de comandos e a ordem.

A ordem de processamento importa e não é arbitrária: os excertos são
contextualizados **agrupados por documento**, com o documento inteiro no
início do prompt, porque é isso que permite à cache de prompt do fornecedor
reaproveitar o prefixo estável. Intercalar documentos anula essa cache e
transforma o estágio mais caro em muito mais caro (ADR 52).
"""

import argparse
import asyncio
import logging
from pathlib import Path

import yaml

from src.api.logging_config import configure_logging
from src.ingestion import pipeline
from src.models.contracts import ChunkContext
from src.tools import llm, prompts

logger = logging.getLogger(__name__)

CONTEXT_PROMPT_NAME = "ingestion_context"
CORPUS_DIR = Path("data/corpus")
REPORT_PATH = Path("ingestion_report.json")


async def _descritor():
    """Devolve a função que gera a frase de contexto, já com o prompt
    ativo carregado uma vez (não uma vez por excerto)."""
    loaded = await prompts.get_active_prompt(CONTEXT_PROMPT_NAME)
    versao = f"{loaded.name}:{loaded.version}"

    async def descrever(documento: str, excerto: str) -> str:
        completion = await llm.complete(
            loaded.template.format(documento=documento, excerto=excerto),
            response_model=ChunkContext,
            prompt_version=versao,
        )
        return completion.parsed.context

    return descrever


async def ingest(corpus_dir: Path, version: int, *, contextualizar: bool) -> dict:
    manifest = yaml.safe_load((corpus_dir / "manifest.yaml").read_text()) or {}
    entradas = manifest.get("documents") or []
    if not entradas:
        logger.warning("ingestion_empty_manifest", extra={"corpus_dir": str(corpus_dir)})

    descrever = await _descritor() if contextualizar else None
    todos: list[pipeline.Chunk] = []
    rejeitados: list[dict] = []
    fundidos: list[dict] = []

    for entrada in entradas:
        caminho = corpus_dir / entrada["file"]
        texto, boilerplate = pipeline.load_pdf(caminho)
        if boilerplate:
            logger.info(
                "ingestion_boilerplate_stripped",
                extra={"file": entrada["file"], "lines": boilerplate[:20]},
            )
        chunks, rejeitados_doc, fundidos_doc = pipeline.chunk_document(texto, entrada["file"])
        rejeitados.extend(rejeitados_doc)
        fundidos.extend(fundidos_doc)

        if descrever is not None:
            # Agrupado por documento, de propósito — ver docstring do módulo.
            chunks = await pipeline.contextualize(chunks, texto, descrever)

        chunks, problemas = pipeline.enrich(chunks, entrada)
        rejeitados.extend(problemas)
        todos.extend(chunks)
        logger.info(
            "ingestion_document_done",
            extra={"file": entrada["file"], "chunks": len(chunks)},
        )

    colecao = await pipeline.index_chunks(todos, version) if todos else ""
    relatorio = pipeline.build_report(
        documentos=len(entradas),
        chunks=todos,
        rejeitados=rejeitados,
        fundidos=fundidos,
        modelo_denso="text-embedding-3-small",
        modelo_esparso=pipeline.SPARSE_MODEL,
        colecao=colecao,
    )
    pipeline.write_report(relatorio, REPORT_PATH)
    return relatorio


def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser(description="Ingestão do corpus ESG para o Qdrant.")
    parser.add_argument("--corpus-dir", type=Path, default=CORPUS_DIR)
    parser.add_argument("--version", type=int, default=1, help="esg_corpus_v{N}")
    parser.add_argument(
        "--skip-context",
        action="store_true",
        help="Salta a contextualização por LLM — o único estágio que custa dinheiro.",
    )
    parser.add_argument(
        "--publish",
        action="store_true",
        help="Aponta o alias esg_corpus para esta versão (troca blue/green).",
    )
    args = parser.parse_args()

    relatorio = asyncio.run(
        ingest(args.corpus_dir, args.version, contextualizar=not args.skip_context)
    )
    print(
        f"{relatorio['documents']} documentos, {relatorio['chunks']} excertos, "
        f"{relatorio['rejected_count']} rejeitados -> {relatorio['collection']}"
    )

    if args.publish and relatorio["chunks"]:
        from src.tools import qdrant

        asyncio.run(qdrant.publish_corpus_alias(args.version))
        print(f"alias {qdrant.CORPUS_ALIAS} -> {relatorio['collection']}")


if __name__ == "__main__":
    main()

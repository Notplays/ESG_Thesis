"""Ponto de entrada da ingestão. Fase 4, proposta §5.7 estágio 0.

Corrido por `make ingest` como trabalho one-shot, NUNCA dentro do processo
de serviço. Encadeia os estágios de `pipeline.py`; a lógica está lá, aqui
fica só a linha de comandos e a ordem.

O excerto é contextualizado contra a SUA SECÇÃO, não contra o documento
inteiro, com um cabeçalho de identidade vindo do manifest. Medido (ADR 129):
o documento inteiro por excerto custava 47x mais tokens de entrada e, com a
quota de 50k tokens/minuto do deployment, tornava os relatórios grandes
impossíveis de ingerir — o da Polónia tem 126k tokens num só prompt. A
identidade do documento vem do manifest porque, dada só a secção, o modelo
inventou um título de relatório plausível num excerto em cinco.
"""

import argparse
import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path

import yaml

from src.api.logging_config import configure_logging
from src.ingestion import pipeline
from src.models.contracts import ChunkContext
from src.tools import llm, prompts

logger = logging.getLogger(__name__)

CONTEXT_PROMPT_NAME = "ingestion_context"
# Medido (ADR 128/129): 384 dos 485 tokens de saída eram raciocínio, para
# escrever duas frases. Com "minimal", 84 tokens e a mesma frase.
CONTEXT_REASONING_EFFORT = os.environ.get("INGESTION_REASONING_EFFORT", "minimal").strip()
CORPUS_DIR = Path("data/corpus")
REPORT_PATH = Path("ingestion_report.json")
# Cache das frases de contexto, por chunk_id determinístico.
#
# A contextualização é o ÚNICO estágio que custa dinheiro; indexar é grátis e
# repetível. Sem esta cache, uma falha ao indexar — que aconteceu, o
# deployment de embeddings tem 425k tokens/minuto e o lote 17 levou 429 —
# deita fora o trabalho pago de todos os excertos. A assimetria tem de
# aparecer no desenho: paga-se uma vez, reindexa-se as vezes que forem
# precisas (ADR 130).
CONTEXT_CACHE_PATH = Path("data/corpus/.context_cache.json")


async def _descritor():
    """Devolve a função que gera a frase de contexto, já com o prompt
    ativo carregado uma vez (não uma vez por excerto)."""
    loaded = await prompts.get_active_prompt(CONTEXT_PROMPT_NAME)
    versao = f"{loaded.name}:{loaded.version}"

    async def descrever(cabecalho: str, seccao: str, excerto: str) -> str:
        completion = await llm.complete(
            loaded.template.format(cabecalho=cabecalho, seccao=seccao, excerto=excerto),
            response_model=ChunkContext,
            prompt_version=versao,
            reasoning_effort=CONTEXT_REASONING_EFFORT,
            # A ingestão é um trabalho one-shot sem utilizador à espera: pode
            # esperar o que for preciso pela quota. O tecto do caminho de
            # serviço (30s) não faz sentido aqui.
            timeout=180.0,
        )
        return completion.parsed.context

    return descrever


def _load_context_cache() -> dict[str, str]:
    if not CONTEXT_CACHE_PATH.exists():
        return {}
    try:
        return json.loads(CONTEXT_CACHE_PATH.read_text())
    except (OSError, ValueError):
        logger.warning(
            "ingestion_context_cache_unreadable", extra={"path": str(CONTEXT_CACHE_PATH)}
        )
        return {}


def _save_context_cache(cache: dict[str, str]) -> None:
    CONTEXT_CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=1))


def cache_key(chunk: pipeline.Chunk) -> str:
    """A chave da cache: o `chunk_id` E um hash do texto (ADR 346).

    Só o `chunk_id` não chegava. Ele é o hash da fonte e da POSIÇÃO, e a mesma
    posição pode ter outro texto: medido a 2026-11-23, depois de o `pypdf`
    subir de 6.19 para 6.21 (CVEs), 535 de 1786 excertos dos documentos antigos
    mudaram de texto com o mesmo id, e a cache deu-lhes contextos escritos para o
    texto antigo — sem erro, sem aviso. Com o texto na chave, um contexto nunca é
    reaproveitado para outro texto: falha a cache e paga-se de novo."""
    return f"{chunk.chunk_id}:{hashlib.sha256(chunk.text.encode()).hexdigest()[:16]}"


def _cached_describer(descrever, cache: dict[str, str], chunks: list[pipeline.Chunk]):
    """Envolve `descrever` para não repetir o que já foi pago, pela `cache_key`."""
    por_texto = {c.text: cache_key(c) for c in chunks}

    async def envolvido(cabecalho: str, seccao: str, excerto: str) -> str:
        chave = por_texto.get(excerto)
        if chave and chave in cache:
            return cache[chave]
        contexto = await descrever(cabecalho, seccao, excerto)
        if chave:
            cache[chave] = contexto
        return contexto

    return envolvido


async def ingest(
    corpus_dir: Path, version: int, *, contextualizar: bool, collection: str | None = None
) -> dict:
    manifest = yaml.safe_load((corpus_dir / "manifest.yaml").read_text()) or {}
    entradas = manifest.get("documents") or []
    if not entradas:
        logger.warning("ingestion_empty_manifest", extra={"corpus_dir": str(corpus_dir)})

    descrever = await _descritor() if contextualizar else None
    cache = _load_context_cache()
    if cache:
        logger.info("ingestion_context_cache_loaded", extra={"entries": len(cache)})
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
            chunks = await pipeline.contextualize(
                chunks, entrada, _cached_describer(descrever, cache, chunks)
            )
            # Gravado por documento, não no fim: uma falha a meio não pode
            # custar o que já foi pago.
            _save_context_cache(cache)

        chunks, problemas = pipeline.enrich(chunks, entrada)
        rejeitados.extend(problemas)
        todos.extend(chunks)
        logger.info(
            "ingestion_document_done",
            extra={"file": entrada["file"], "chunks": len(chunks)},
        )

    colecao = await pipeline.index_chunks(todos, version, collection=collection) if todos else ""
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
    parser.add_argument(
        "--collection",
        help=(
            "Coleção alvo fora da rotação blue/green — só para o corpus "
            "adversarial (caso X-08). Incompatível com --publish."
        ),
    )
    args = parser.parse_args()

    if args.collection and args.publish:
        # Guarda e não convenção: o corpus adversarial contém uma instrução
        # embutida, e apontar-lhe o alias contaminaria TODAS as respostas do
        # sistema. Um erro aqui é mais barato do que a nota na documentação que
        # ninguém lê a tempo (ADR 160).
        parser.error("--publish nunca pode apontar o alias para uma coleção fora da rotação")

    relatorio = asyncio.run(
        ingest(
            args.corpus_dir,
            args.version,
            contextualizar=not args.skip_context,
            collection=args.collection,
        )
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

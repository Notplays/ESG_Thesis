"""Qdrant client wrapper. Fase 2.5 / Fase 4 (IMPLEMENTATION_PLAN.md).

Duas coleções, mesmo modelo de embedding nas duas (proposta §5.17):
- indicator_metadata: cascata híbrida de resolução (§5.16), criada na Fase 2.
- esg_corpus_v{N}: corpus RAG dense+sparse, versionado blue/green (§5.7),
  construída pelo pipeline em src/ingestion/ (Fase 4) — nunca escrita
  diretamente pelos agentes de serving.
"""


async def hybrid_search(collection: str, query: str, top_k: int = 10) -> list[dict]:
    """Dense + sparse fundidos server-side (RRF); usado por context_rag e pela
    cascata semântica de resolução de indicadores."""
    raise NotImplementedError("Fase 2/4: retrieval Qdrant")

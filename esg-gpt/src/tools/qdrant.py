"""Qdrant client wrapper. Fase 2.5 / Fase 4 (IMPLEMENTATION_PLAN.md).

Duas coleções, mesmo modelo de embedding nas duas (proposta §5.17):
- indicator_metadata: cascata híbrida de resolução (§5.16), criada e usada
  já na Fase 2 — dense-only (cosseno), ~80 pontos, não precisa de fusão
  sparse+dense. Funções próprias abaixo (ensure_indicator_collection,
  upsert_indicators, search_indicators), não hybrid_search.
- esg_corpus_v{N}: corpus RAG dense+sparse, versionado blue/green (§5.7),
  construída pelo pipeline em src/ingestion/ (Fase 4) — nunca escrita
  diretamente pelos agentes de serving. hybrid_search (RRF) fica para essa
  fase, quando o formato dos chunks/sparse vectors estiver decidido.

Ponto Qdrant exige ID inteiro ou UUID — não aceita strings arbitrárias
como "SP.POP.TOTL" diretamente. Usa-se um UUID5 determinístico derivado do
código do indicador (mesmo código -> mesmo ID sempre), para que reingerir
seja upsert idempotente, não duplicação.
"""

import os
import uuid

from qdrant_client import AsyncQdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

from src.tools.embeddings import EMBEDDING_DIM

INDICATOR_COLLECTION = "indicator_metadata"
_POINT_ID_NAMESPACE = uuid.UUID("6f9c2b0e-6b0a-4c8a-9f0a-3a2f4a0b8b1a")

_client: AsyncQdrantClient | None = None


def get_client() -> AsyncQdrantClient:
    global _client
    if _client is None:
        _client = AsyncQdrantClient(url=os.environ["QDRANT_URL"])
    return _client


def _point_id(indicator_code: str) -> str:
    return str(uuid.uuid5(_POINT_ID_NAMESPACE, indicator_code))


async def ensure_indicator_collection() -> None:
    client = get_client()
    if not await client.collection_exists(INDICATOR_COLLECTION):
        await client.create_collection(
            INDICATOR_COLLECTION,
            vectors_config=VectorParams(size=EMBEDDING_DIM, distance=Distance.COSINE),
        )


async def upsert_indicators(indicators: list[tuple[str, str, list[float]]]) -> None:
    """indicators: [(indicator_code, name, vector), ...]."""
    client = get_client()
    points = [
        PointStruct(id=_point_id(code), vector=vector, payload={"code": code, "name": name})
        for code, name, vector in indicators
    ]
    await client.upsert(INDICATOR_COLLECTION, points=points)


async def prune_indicators(current_codes: set[str]) -> int:
    """Remove pontos cujo `code` já não está em current_codes — achado ao
    vivo (docs/decisions.md, ADR 23) implementando Structured Retrieval:
    upsert_indicators é só adição/atualização, nunca limpou pontos órfãos
    de indicadores removidos do catálogo (ex. EN.ATM.CO2E.PC, arquivado
    pelo World Bank, ficou como ponto fantasma em indicator_metadata muito
    depois de sair de indicator_catalog — o fallback semântico encontrava-o
    e resolvia com confiança para um indicador cuja API de DADOS já não
    serve nada). Devolve quantos pontos foram removidos."""
    client = get_client()
    stale_ids = [
        point.id
        async for point in _scroll_all(client)
        if point.payload["code"] not in current_codes
    ]
    if stale_ids:
        await client.delete(INDICATOR_COLLECTION, points_selector=stale_ids)
    return len(stale_ids)


async def _scroll_all(client: AsyncQdrantClient):
    offset = None
    while True:
        points, offset = await client.scroll(
            INDICATOR_COLLECTION, with_payload=True, limit=256, offset=offset
        )
        for point in points:
            yield point
        if offset is None:
            break


async def search_indicators(
    query_vector: list[float], top_k: int = 3
) -> list[tuple[str, str, float]]:
    """Retorna [(indicator_code, name, score), ...], score = similaridade cosseno."""
    client = get_client()
    response = await client.query_points(
        INDICATOR_COLLECTION, query=query_vector, limit=top_k, with_payload=True
    )
    return [(p.payload["code"], p.payload["name"], p.score) for p in response.points]


async def hybrid_search(collection: str, query: str, top_k: int = 10) -> list[dict]:
    """Dense + sparse fundidos server-side (RRF) — Fase 4 (esg_corpus), não
    implementado ainda: formato de chunk/sparse vector fica decidido no
    pipeline de ingestão (src/ingestion/)."""
    raise NotImplementedError("Fase 4: retrieval híbrido Qdrant (esg_corpus)")

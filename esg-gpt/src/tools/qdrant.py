"""Qdrant client wrapper.

Two collections, same embedding model for both:
- indicator_metadata: semantic fallback for indicator resolution — dense
  only (cosine), small enough to not need sparse+dense fusion. Its own
  functions below, not `hybrid_search`.
- esg_corpus_v{N}: dense+sparse RAG corpus, built by the ingestion pipeline
  (src/ingestion/), never written directly by serving-side agents.
  `hybrid_search` (RRF) is not implemented yet.

Qdrant points require an integer or UUID id, not an arbitrary string like
"SP.POP.TOTL" — a deterministic UUID5 derived from the indicator code
makes re-ingestion an idempotent upsert instead of a duplicate.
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
    """Removes points whose `code` is no longer in current_codes.
    upsert_indicators only adds/updates — without this, an indicator
    archived by the World Bank stays as a ghost point in
    indicator_metadata long after leaving indicator_catalog, and the
    semantic fallback keeps confidently resolving to an indicator whose
    data API no longer serves anything. Returns the number of points
    removed."""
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
    """Returns [(indicator_code, name, score), ...], score = cosine similarity."""
    client = get_client()
    response = await client.query_points(
        INDICATOR_COLLECTION, query=query_vector, limit=top_k, with_payload=True
    )
    return [(p.payload["code"], p.payload["name"], p.score) for p in response.points]


async def hybrid_search(collection: str, query: str, top_k: int = 10) -> list[dict]:
    """Server-side dense+sparse fusion (RRF) — not implemented yet; the
    chunk/sparse-vector format is decided by the ingestion pipeline."""
    raise NotImplementedError("Qdrant hybrid retrieval (esg_corpus)")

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
from qdrant_client.models import (
    Distance,
    PointStruct,
    SparseVector,
    SparseVectorParams,
    VectorParams,
)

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


CORPUS_COLLECTION_PREFIX = "esg_corpus_v"
CORPUS_ALIAS = "esg_corpus"
DENSE_VECTOR = "dense"
SPARSE_VECTOR = "sparse"


def corpus_collection(version: int) -> str:
    return f"{CORPUS_COLLECTION_PREFIX}{version}"


def chunk_point_id(chunk_id: str) -> str:
    """UUID5 do id determinístico do excerto — mesma razão dos indicadores:
    reingerir o mesmo corpus é um upsert idempotente, não uma duplicação."""
    return str(uuid.uuid5(_POINT_ID_NAMESPACE, chunk_id))


async def ensure_corpus_collection(version: int) -> str:
    """Cria a coleção versionada com os DOIS vetores por ponto.

    O esparso não é um extra: é o que permite a fusão híbrida com RRF do
    lado do servidor, que é a condição C2 da ablação de H3. Sem ele, essa
    condição não é configurável — teria de ser outro caminho de código.
    """
    client = get_client()
    nome = corpus_collection(version)
    if not await client.collection_exists(nome):
        await client.create_collection(
            nome,
            vectors_config={
                DENSE_VECTOR: VectorParams(size=EMBEDDING_DIM, distance=Distance.COSINE)
            },
            sparse_vectors_config={SPARSE_VECTOR: SparseVectorParams()},
        )
    return nome


async def upsert_chunks(collection: str, pontos: list[dict]) -> None:
    """pontos: [{chunk_id, dense, sparse: {indices, values}, payload}, ...]."""
    client = get_client()
    await client.upsert(
        collection,
        points=[
            PointStruct(
                id=chunk_point_id(p["chunk_id"]),
                vector={
                    DENSE_VECTOR: p["dense"],
                    SPARSE_VECTOR: SparseVector(
                        indices=p["sparse"]["indices"], values=p["sparse"]["values"]
                    ),
                },
                payload=p["payload"],
            )
            for p in pontos
        ],
    )


async def publish_corpus_alias(version: int) -> None:
    """Aponta o alias para a versão nova — a troca blue/green.

    É isto que torna a reingestão reversível: o serviço lê sempre pelo
    alias, e uma ingestão falhada deixa o alias onde estava."""
    client = get_client()
    await client.update_collection_aliases(
        change_aliases_operations=[
            {"delete_alias": {"alias_name": CORPUS_ALIAS}},
        ]
        if CORPUS_ALIAS in {a.alias_name for a in (await client.get_aliases()).aliases}
        else []
    )
    await client.update_collection_aliases(
        change_aliases_operations=[
            {
                "create_alias": {
                    "collection_name": corpus_collection(version),
                    "alias_name": CORPUS_ALIAS,
                }
            }
        ]
    )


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

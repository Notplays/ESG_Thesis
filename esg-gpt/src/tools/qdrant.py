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
    FieldCondition,
    Filter,
    MatchValue,
    PayloadSchemaType,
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
# Uma secção tem poucas folhas (o nível acima é 1024 tokens, a folha 384),
# por isso trazemos a secção inteira e filtramos a janela em memória — mais
# simples e mais correto do que adivinhar um `limit` à volta do centro.
_MAX_SECTION_LEAVES = 64
SOURCE_FIELD = "source_file"
PARENT_FIELD = "parent_id"
# Campos em lista: o Qdrant indexa-os como keyword e faz corresponder por
# QUALQUER elemento, que é a semântica que um documento multi-país exige.
FILTER_FIELDS = ("countries", "themes", "pillars")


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
    # Sem índice, filtrar a expansão de vizinhos seria uma varredura da
    # coleção. Com ele, é um lookup — e é o que torna a fronteira de secção
    # barata o suficiente para ser sempre aplicada (ADR 122).
    for campo in (SOURCE_FIELD, PARENT_FIELD, *FILTER_FIELDS):
        await client.create_payload_index(nome, campo, PayloadSchemaType.KEYWORD)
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


async def fetch_section_neighbours(collection: str, chunk: dict, *, janela: int = 1) -> list[dict]:
    """Excertos vizinhos do `chunk`, DENTRO do mesmo documento e da mesma secção.

    A fronteira não é opcional nem é escolha de quem chama: o filtro por
    `source_file` E `parent_id` está aqui dentro. Sem ele, a expansão por
    posição atravessaria documentos — a `section_position` só é única dentro
    de uma secção, e duas fontes diferentes partilham o valor 7 — e devolveria
    o parágrafo errado, de outro relatório, sem nada que o sinalizasse. É o
    mesmo modo de falha que a construção de valores torna impossível no eixo
    numérico; aqui fecha-se no índice (ADR 122).

    Devolve os vizinhos por ordem de leitura, sem o próprio excerto.
    """
    centro = chunk["section_position"]
    client = get_client()
    pontos, _ = await client.scroll(
        collection,
        scroll_filter=Filter(
            must=[
                FieldCondition(key=SOURCE_FIELD, match=MatchValue(value=chunk[SOURCE_FIELD])),
                FieldCondition(key=PARENT_FIELD, match=MatchValue(value=chunk[PARENT_FIELD])),
            ]
        ),
        limit=_MAX_SECTION_LEAVES,
        with_payload=True,
    )
    vizinhos = [
        ponto.payload
        for ponto in pontos
        if ponto.payload["section_position"] != centro
        and abs(ponto.payload["section_position"] - centro) <= janela
    ]
    return sorted(vizinhos, key=lambda p: p["section_position"])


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

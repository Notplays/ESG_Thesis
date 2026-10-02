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

import logging
import os
import uuid

from qdrant_client import AsyncQdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    Fusion,
    FusionQuery,
    MatchAny,
    MatchValue,
    PayloadSchemaType,
    PointStruct,
    Prefetch,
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
logger = logging.getLogger(__name__)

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


async def ensure_corpus_collection(version: int, *, name: str | None = None) -> str:
    """Cria a coleção versionada com os DOIS vetores por ponto.

    O esparso não é um extra: é o que permite a fusão híbrida com RRF do
    lado do servidor, que é a condição C2 da ablação de H3. Sem ele, essa
    condição não é configurável — teria de ser outro caminho de código.
    """
    client = get_client()
    # `name` serve coleções que NÃO fazem parte da rotação blue/green — hoje só
    # a adversarial do caso X-08. Deliberadamente fora do padrão
    # esg_corpus_v{N}: o alias nunca deve poder apontar para ela, e é o nome
    # que o impede (ADR 160).
    nome = name or corpus_collection(version)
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


# Quantos candidatos cada ramo traz ANTES da fusão. Maior que o top_k final
# de propósito: o RRF funde por posição, e um excerto que só aparece no ramo
# esparso precisa de lá estar para poder subir.
_PREFETCH_MULTIPLIER = 4


async def search_corpus(
    query: str,
    *,
    top_k: int = 10,
    hybrid: bool = True,
    countries: list[str] | None = None,
    collection: str = CORPUS_ALIAS,
) -> list[dict]:
    """Recuperação sobre o corpus. `hybrid` é a ÚNICA variável entre a
    baseline e a condição C2 da ablação de H3 (proposta §7.1).

    Com `hybrid=False` corre só o vetor denso (cosseno) — a baseline. Com
    `hybrid=True`, denso e esparso são fundidos por RRF **do lado do
    servidor**: é para isso que a ingestão guarda os dois vetores por ponto,
    e é o que torna a condição configurável em vez de um fork de código.

    O RRF funde POSIÇÕES, não pontuações, porque as duas não são
    comparáveis: um cosseno vive entre -1 e 1 e uma pontuação BM25 não tem
    limite superior e depende do corpus. Somá-las seria juntar unidades
    diferentes.

    `countries` filtra por país — seguro porque o código é resolvido
    deterministicamente a montante. Não há filtro por tema: as etiquetas do
    manifest são sub-declaradas face ao conteúdo (medido na ADR 123), e um
    filtro esconderia excertos que existem.
    """
    from src.tools import embeddings

    client = get_client()
    denso = (await embeddings.embed([query]))[0]

    filtro = (
        Filter(must=[FieldCondition(key="countries", match=MatchAny(any=countries))])
        if countries
        else None
    )

    if not hybrid:
        resposta = await client.query_points(
            collection,
            query=denso,
            using=DENSE_VECTOR,
            limit=top_k,
            query_filter=filtro,
            with_payload=True,
        )
        return _as_chunks(resposta.points)

    from src.ingestion.pipeline import sparse_vectors

    esparso = sparse_vectors([query])[0]
    prefetch_limit = top_k * _PREFETCH_MULTIPLIER
    resposta = await client.query_points(
        collection,
        prefetch=[
            Prefetch(query=denso, using=DENSE_VECTOR, limit=prefetch_limit, filter=filtro),
            Prefetch(
                query=SparseVector(indices=esparso["indices"], values=esparso["values"]),
                using=SPARSE_VECTOR,
                limit=prefetch_limit,
                filter=filtro,
            ),
        ],
        query=FusionQuery(fusion=Fusion.RRF),
        limit=top_k,
        with_payload=True,
    )
    return _as_chunks(resposta.points)


def _as_chunks(points) -> list[dict]:
    """Payload mais a pontuação do estágio 1.

    A pontuação é guardada separadamente do rerank porque a §7.1 reporta
    Recall@10 sobre esta e Recall@3/MRR sobre a outra — juntá-las tornaria
    as duas fases inseparáveis na auditoria."""
    return [
        {
            **(ponto.payload or {}),
            "chunk_id": (ponto.payload or {}).get("chunk_id") or str(ponto.id),
            "score": ponto.score,
        }
        for ponto in points
    ]


async def hybrid_search(collection: str, query: str, top_k: int = 10) -> list[dict]:
    """Compatibilidade com a assinatura antiga do stub."""
    return await search_corpus(query, top_k=top_k, hybrid=True, collection=collection)


_corpus_countries: frozenset[str] | None = None


async def corpus_countries(collection: str | None = None) -> frozenset[str]:
    """Os países que o corpus COBRE, lidos dos payloads uma vez por processo.

    É um FACTO sobre o corpus, não um juízo sobre uma pergunta, e é isso que o
    torna utilizável para decidir regime (ADR 198). Sem ele o sistema não
    distinguia duas coisas opostas: "não há documento sobre este país" — onde o
    Knowledge Mode é a resposta certa — de "há documento e a query não passou a
    barra de relevância", onde desistir é perder material que existe.

    Em cache no processo porque o corpus só muda por uma ingestão nova, que
    reinicia o serviço. Uma falha devolve o conjunto VAZIO e nunca levanta: quem
    chama trata "não sei" como "não afirmo nada", que é o comportamento que já
    tinha antes de esta função existir.
    """
    from src.ingestion import vocab

    global _corpus_countries
    if _corpus_countries is not None:
        return _corpus_countries
    nome = collection or CORPUS_ALIAS
    paises: set[str] = set()
    try:
        client = get_client()
        offset = None
        while True:
            points, offset = await client.scroll(
                nome, with_payload=["countries"], limit=256, offset=offset
            )
            for point in points:
                for codigo in (point.payload or {}).get("countries") or []:
                    # `"multi"` é a sentinela dos documentos transversais (um
                    # relatório de síntese sobre dezenas de economias) e NÃO é um
                    # país: incluí-la punha um pseudo-país no conjunto de
                    # cobertura (ADR 203). Só códigos ISO3 contam.
                    if codigo != vocab.MULTI and len(codigo) == 3 and codigo.isupper():
                        paises.add(codigo)
            if offset is None:
                break
    except Exception:  # noqa: BLE001 - um facto indisponível não é um erro do turno
        logger.exception("corpus_countries_unavailable")
        return frozenset()
    _corpus_countries = frozenset(paises)
    return _corpus_countries

"""H3 — a lexical baseline: BM25 alone, measured like the four conditions.

The supervisor's revision asks for BM25 as a lexical baseline next to dense
retrieval. The corpus collection already stores a BM25 sparse vector per chunk
(`Qdrant/bm25`, the lexical half of the hybrid RRF condition), so no index is
built: this wrapper replaces the hybrid query in `qdrant.search_corpus` with the
sparse prefetch alone and then runs the SAME measurer as C0–C3
(`scripts/thesis/measure_h3.py`): same question translation, country filter, top-10
window and interleaving, no reranker.

Run from a checkout of the system under test:

    cd <worktree> && RETRIEVAL_MODE=hybrid RERANK_ENABLED=false \\
        python /path/to/evals/h3_bm25.py --datasets ... --out bm25.json
"""

import os
import runpy
import sys

sys.path.insert(0, os.getcwd())  # the worktree's src/scripts, not this file's checkout


def _so_bm25():
    from qdrant_client.models import FieldCondition, Filter, MatchAny, SparseVector

    from src.ingestion.pipeline import sparse_vectors
    from src.tools import qdrant

    async def search_corpus(query, *, top_k=10, hybrid=True, countries=None, collection=None):
        if not hybrid:
            raise RuntimeError("the BM25 baseline runs with RETRIEVAL_MODE=hybrid")
        filtro = (
            Filter(must=[FieldCondition(key="countries", match=MatchAny(any=countries))])
            if countries
            else None
        )
        esparso = sparse_vectors([query])[0]
        resposta = await qdrant.get_client().query_points(
            collection or qdrant.CORPUS_ALIAS,
            query=SparseVector(indices=esparso["indices"], values=esparso["values"]),
            using=qdrant.SPARSE_VECTOR,
            limit=top_k,
            query_filter=filtro,
            with_payload=True,
        )
        return qdrant._as_chunks(resposta.points)

    qdrant.search_corpus = search_corpus


def main() -> None:
    if os.environ.get("RETRIEVAL_MODE", "hybrid") != "hybrid" or os.environ.get(
        "RERANK_ENABLED", "true"
    ).lower() not in {"0", "false", "no"}:
        sys.exit("run with RETRIEVAL_MODE=hybrid RERANK_ENABLED=false")
    _so_bm25()
    sys.argv = ["measure_h3", *sys.argv[1:]]
    runpy.run_module("scripts.thesis.measure_h3", run_name="__main__")


if __name__ == "__main__":
    main()

"""Embed indicator_catalog into the Qdrant indicator_metadata collection —
the semantic layer of the resolution cascade. Run after
scripts/seed_indicator_catalog.py.

upsert_indicators uses a deterministic UUID5 per indicator_code, so
re-ingesting after a catalog update only updates existing points, never
duplicates — but upsert alone never REMOVES points for indicators that
left the catalog. An archived indicator can leave a ghost point that beats
the semantic fallback over the current correct one, so prune_indicators()
always runs right after the upsert.

Embedded text is "{name}. {source_note}" when available — gives semantic
retrieval more context than just the short indicator name (useful for
vague or cross-lingual queries, the whole point of this layer).

Run: uv run --env-file .env python -m scripts.seed_indicator_metadata_qdrant
"""

import asyncio
import logging

from sqlalchemy import select

from src.api.db import get_session_factory
from src.api.logging_config import configure_logging
from src.models.db import IndicatorCatalog
from src.tools import qdrant
from src.tools.embeddings import embed

logger = logging.getLogger(__name__)


async def sync_qdrant_from_catalog() -> tuple[int, int]:
    """Re-embeds every indicator_catalog row into Qdrant and prunes
    whatever's left over — the full semantic-layer sync, re-usable by any
    caller that just upserted indicator_catalog (this script's own main,
    and scripts/sync_indicator_catalog_from_origin.py). Returns (seeded,
    pruned) counts."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        # SÓ os indicadores ESG. Um denominador na camada semântica seria
        # oferecido como resposta — "qual o indicador de poluição do Brasil"
        # podia resolver para "população total" — e é isso que o papel existe
        # para impedir (ADR 177). O prune a seguir usa o mesmo conjunto, por
        # isso os denominadores nunca entram nem são procurados lá.
        rows = (
            await session.scalars(select(IndicatorCatalog).where(IndicatorCatalog.role == "esg"))
        ).all()

    texts = [f"{row.name}. {row.source_note}" if row.source_note else row.name for row in rows]
    vectors = await embed(texts)

    await qdrant.ensure_indicator_collection()
    await qdrant.upsert_indicators(
        [(row.indicator_code, row.name, vector) for row, vector in zip(rows, vectors, strict=True)]
    )
    pruned = await qdrant.prune_indicators({row.indicator_code for row in rows})
    return len(rows), pruned


async def main() -> None:
    configure_logging()
    seeded, pruned = await sync_qdrant_from_catalog()
    logger.info("indicator_metadata_seeded", extra={"count": seeded, "pruned": pruned})


if __name__ == "__main__":
    asyncio.run(main())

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


async def main() -> None:
    configure_logging()
    logger = logging.getLogger(__name__)

    session_factory = get_session_factory()
    async with session_factory() as session:
        rows = (await session.scalars(select(IndicatorCatalog))).all()

    texts = [f"{row.name}. {row.source_note}" if row.source_note else row.name for row in rows]
    vectors = await embed(texts)

    await qdrant.ensure_indicator_collection()
    await qdrant.upsert_indicators(
        [(row.indicator_code, row.name, vector) for row, vector in zip(rows, vectors, strict=True)]
    )
    pruned = await qdrant.prune_indicators({row.indicator_code for row in rows})

    logger.info("indicator_metadata_seeded", extra={"count": len(rows), "pruned": pruned})


if __name__ == "__main__":
    asyncio.run(main())

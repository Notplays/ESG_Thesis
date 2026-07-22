"""Embed indicator_catalog into the Qdrant indicator_metadata collection.

Fase 2.5 (IMPLEMENTATION_PLAN.md item 5) — camada semântica da cascata
híbrida (proposta §5.16). Corre depois de scripts/seed_indicator_catalog.py
(precisa dos ~80 indicadores já em Postgres). upsert_indicators usa um
UUID5 determinístico por indicator_code (src/tools/qdrant.py), então
reingerir depois de uma atualização mensal do catálogo (ADR 7) só atualiza
os pontos existentes, nunca duplica — mas upsert por si só NUNCA remove
pontos de indicadores que saíram do catálogo. ADR 23 (docs/decisions.md):
descoberto ao vivo que isto deixava um ponto fantasma (EN.ATM.CO2E.PC,
indicador arquivado pelo World Bank, removido do catálogo mas nunca do
Qdrant) a vencer o fallback semântico sobre o indicador atual correto —
por isso prune_indicators() corre sempre a seguir ao upsert.

O texto embutido é "{name}. {source_note}" quando há source_note — dá ao
retrieval semântico mais contexto do que só o nome curto do indicador
(útil para queries vagas/cross-lingual, o propósito desta camada).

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

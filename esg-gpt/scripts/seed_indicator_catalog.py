"""Seed indicator_catalog from scratch, from the local scripts/esg_
indicators.json (World Bank source=75 codes — see that file).

For a new or reset database only. To keep an already-running database in
sync over time, use sync_indicator_catalog_from_origin.py instead: it
fetches the list from GitHub rather than this local disk, so it doesn't
depend on this working tree being up to date.

Run: uv run --env-file .env python -m scripts.seed_indicator_catalog
"""

import asyncio
import json
import logging
from pathlib import Path

from src.api.logging_config import configure_logging
from src.tools.worldbank import ingest_indicator_catalog

INDICATORS_PATH = Path(__file__).resolve().parent / "esg_indicators.json"


def load_indicator_codes() -> list[str]:
    """Every code in scripts/esg_indicators.json, sorted. Names in the
    file are ignored — ingest_indicator_catalog fetches each code's real
    name/metadata itself."""
    data: dict[str, str] = json.loads(INDICATORS_PATH.read_text())
    return sorted(data)


async def main() -> None:
    """Upserts every committed code into indicator_catalog — no diffing,
    no filtering, just all of it."""
    configure_logging()
    logger = logging.getLogger(__name__)
    codes = load_indicator_codes()
    logger.info("seed_indicator_catalog_start", extra={"count": len(codes)})
    await ingest_indicator_catalog(codes)
    logger.info("seed_indicator_catalog_done")


if __name__ == "__main__":
    asyncio.run(main())

"""Seed indicator_catalog from the World Bank's dedicated ESG source
(`api.worldbank.org/v2/source/75/indicator`, "Environment, Social and
Governance (ESG) Data") — not invented, fetched live.

The actual code list lives in scripts/esg_indicators.json, not inline
here — a JSON data file is what scripts/check_indicator_drift.py rewrites
when it applies an upstream change; regenerating a Python literal with
comments programmatically would be far more fragile.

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
    data: dict[str, str] = json.loads(INDICATORS_PATH.read_text())
    return sorted(data)


async def main() -> None:
    configure_logging()
    logger = logging.getLogger(__name__)
    codes = load_indicator_codes()
    logger.info("seed_indicator_catalog_start", extra={"count": len(codes)})
    await ingest_indicator_catalog(codes)
    logger.info("seed_indicator_catalog_done")


if __name__ == "__main__":
    asyncio.run(main())

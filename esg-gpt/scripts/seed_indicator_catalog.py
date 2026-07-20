"""Seed indicator_catalog from the World Bank's dedicated ESG source.

Fase 2 (IMPLEMENTATION_PLAN.md item 7, Scan Tipo A) needs a concrete
indicator list to curate over — this is it. NOT invented: fetched live from
`api.worldbank.org/v2/source/75/indicator` ("Environment, Social and
Governance (ESG) Data"), the World Bank's own dedicated ESG source inside
the same classic API this project already uses. See ADR 5 and ADR 6 in
docs/decisions.md for how the source was chosen and the Scan Tipo A pilot.

The actual code list lives in scripts/esg_indicators.json, not inline here
— a JSON data file is what scripts/check_indicator_drift.py rewrites when
it applies an upstream change (ADR 7, docs/decisions.md); regenerating a
Python literal with comments programmatically would be far more fragile.

Run (module mode — plain `python scripts/...py` puts `scripts/` itself on
sys.path, not the project root, so `from src...` fails):
    uv run --env-file .env python -m scripts.seed_indicator_catalog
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

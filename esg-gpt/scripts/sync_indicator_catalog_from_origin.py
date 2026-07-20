"""VPS-side half of ADR 7 (docs/decisions.md): sync indicator_catalog with
whatever scripts/esg_indicators.json currently says on origin/main.

Deliberately does NOT `git pull` the working tree — this runs from cron on
the same VPS David develops on interactively (VS Code Remote SSH); a pull
here could collide with uncommitted local edits or change files under him
mid-session. Instead it fetches the one file it needs straight from
GitHub's raw content host, bypassing git entirely for this operation.

The monthly GitHub Action (.github/workflows/indicator-drift.yml) commits
upstream changes to esg_indicators.json on origin/main; this script is what
actually makes the live DB (unreachable from GitHub Actions — behind ufw)
catch up.

Run (module mode, see scripts/seed_indicator_catalog.py for why):
    uv run --env-file .env python -m scripts.sync_indicator_catalog_from_origin

Intended to run from cron, offset a day after the monthly Action:
    0 6 2 * * cd /home/david/ESG_Thesis/esg-gpt && \
      /home/david/.local/bin/uv run --env-file .env python \
      -m scripts.sync_indicator_catalog_from_origin >> \
      /home/david/ESG_Thesis/esg-gpt/logs/indicator_sync.log 2>&1
"""

import asyncio
import json
import logging

import httpx

from src.api.logging_config import configure_logging
from src.tools.worldbank import ingest_indicator_catalog

RAW_URL = (
    "https://raw.githubusercontent.com/Notplays/ESG_Thesis/main/esg-gpt/scripts/esg_indicators.json"
)


async def main() -> None:
    configure_logging()
    logger = logging.getLogger(__name__)

    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(RAW_URL)
        resp.raise_for_status()
    codes = sorted(json.loads(resp.text))

    logger.info("sync_indicator_catalog_from_origin_start", extra={"count": len(codes)})
    await ingest_indicator_catalog(codes)
    logger.info("sync_indicator_catalog_from_origin_done")


if __name__ == "__main__":
    asyncio.run(main())

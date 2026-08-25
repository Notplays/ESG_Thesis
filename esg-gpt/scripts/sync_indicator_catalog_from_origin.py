"""VPS-side sync: update indicator_catalog with whatever
scripts/esg_indicators.json currently says on origin/main.

Deliberately does NOT `git pull` the working tree — this runs from cron on
the same VPS used for interactive development; a pull here could collide
with uncommitted local edits mid-session. Instead it fetches the one file
it needs straight from GitHub's raw content host, bypassing git entirely.

The monthly GitHub Action (.github/workflows/indicator-drift.yml) commits
upstream changes to esg_indicators.json on origin/main; this script is
what makes the live DB (unreachable from GitHub Actions, behind ufw) catch
up. Also re-syncs the Qdrant semantic layer right after (embed + prune) —
without this, a new or archived indicator would sit correctly in Postgres
but stay invisible or a ghost, respectively, in the resolution cascade
until someone reran scripts/seed_indicator_metadata_qdrant.py by hand.

Run:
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

from scripts.seed_indicator_metadata_qdrant import sync_qdrant_from_catalog
from src.api.logging_config import configure_logging
from src.tools.worldbank import ingest_indicator_catalog

RAW_URL = (
    "https://raw.githubusercontent.com/Notplays/ESG_Thesis/main/esg-gpt/scripts/esg_indicators.json"
)


async def main() -> None:
    configure_logging()
    logger = logging.getLogger(__name__)
    # Fetch the current indicator catalog from GitHub's raw content host, bypassing git entirely.
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(RAW_URL)
        resp.raise_for_status()
    codes = sorted(json.loads(resp.text))
    # The GitHub Action that commits upstream changes to esg_indicators.json
    # on origin/main runs on the 1st of every month; this cron job runs
    # on the 2nd, so the file should always be up-to-date.
    logger.info("sync_indicator_catalog_from_origin_start", extra={"count": len(codes)})
    await ingest_indicator_catalog(codes)
    logger.info("sync_indicator_catalog_from_origin_done")
    # Sync the Qdrant semantic layer right after (embed + prune) — without
    # this, a new or archived indicator would sit correctly in Postgres but
    # stay invisible or a ghost, respectively, in the resolution cascade
    # until someone reran scripts/seed_indicator_metadata_qdrant.py by hand.
    seeded, pruned = await sync_qdrant_from_catalog()
    logger.info("qdrant_sync_done", extra={"seeded": seeded, "pruned": pruned})


if __name__ == "__main__":
    asyncio.run(main())

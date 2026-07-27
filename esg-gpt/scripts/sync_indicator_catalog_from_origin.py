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

ADR 27/30/31 (docs/decisions.md): também regenera o documento sintético
de metadados a seguir ao upsert — mesmo passo do cron, sem job novo, per
o desenho do ADR 27. Só escreve o ficheiro (data/corpus/generated/
indicator_catalog_overview.md); NUNCA faz `git add`/`git commit` a partir
daqui, ao contrário do job GitHub Action que auto-comita esg_indicators.
json — essa Action corre isolada num runner da CI, este script corre na
MESMA VPS onde David desenvolve interativamente (mesma razão já dada
acima para nunca fazer `git pull` aqui: um commit automático podia
apanhar trabalho não relacionado que esteja staged/uncommitted na altura
errada). O ficheiro gerado fica como diff por commitar — revisto e
commitado manualmente, como qualquer outra mudança neste projeto.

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

from scripts.generate_indicator_corpus_doc import main as regenerate_corpus_doc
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

    logger.info("regenerate_corpus_doc_start")
    await regenerate_corpus_doc()
    logger.info("regenerate_corpus_doc_done")


if __name__ == "__main__":
    asyncio.run(main())

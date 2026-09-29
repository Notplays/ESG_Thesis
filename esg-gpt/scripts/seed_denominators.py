"""Ingere os denominadores de apoio na indicator_catalog (ADR 177).

Separado do `sync_indicator_catalog_from_origin.py` de propósito: esse
reconcilia os 80 indicadores ESG contra a origem no GitHub e apaga o que não
estiver lá. Os denominadores têm o seu próprio ficheiro e o seu próprio papel,
e é isso que os faz sobreviver ao job mensal.

Correr uma vez (e outra vez se `scripts/denominators.json` mudar). Não entra no
cron: quatro séries que não mudam de nome não precisam de sincronização mensal,
e o metadado delas só serve para o `explain_indicator` não ficar sem nome.
"""

import asyncio
import json
import logging
import pathlib

from src.api.logging_config import configure_logging
from src.tools.worldbank import ingest_indicator_catalog

LISTA = pathlib.Path(__file__).with_name("denominators.json")


async def main() -> None:
    configure_logging()
    logger = logging.getLogger(__name__)
    codigos = json.loads(LISTA.read_text())["denominators"]
    logger.info("seed_denominators_start", extra={"count": len(codigos)})
    await ingest_indicator_catalog(codigos, role="denominator")
    logger.info("seed_denominators_done", extra={"codes": codigos})
    print(f"{len(codigos)} denominadores ingeridos: {', '.join(codigos)}")


if __name__ == "__main__":
    asyncio.run(main())

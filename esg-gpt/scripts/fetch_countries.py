"""Fetch the World Bank's country list into scripts/countries.json.

Fase 2.5 (IMPLEMENTATION_PLAN.md item 5, cascata híbrida) needs a
reference {code: {name, iso2}} set to resolve country_code exact/fuzzy
against (src/tools/resolution.py) — same "not invented, fetched live"
precedent as scripts/esg_indicators.json. iso2 is kept alongside name
because users plausibly type 2-letter codes ("PT", "US") and the World
Bank's own id field is ISO3 only (skill worldbank-api) — resolution.py
indexes both as exact-match aliases.

/v2/country mixes real countries with aggregates (regions, income groups,
"World") — region.value == "Aggregates" cleanly distinguishes them
(confirmed live: 295 total entries, 217 real countries).

Unlike esg_indicators.json (monthly drift check, .github/workflows/
indicator-drift.yml — ADR 7), country identity is stable enough that no
automated drift job exists for this file: new country recognition or
renames are rare, deliberate world events, not a maintenance cadence worth
automating. Re-run this script by hand if that ever matters.

Run: uv run python -m scripts.fetch_countries
"""

import asyncio
import json
from pathlib import Path

import httpx

SOURCE_URL = "https://api.worldbank.org/v2/country"
COUNTRIES_PATH = Path(__file__).resolve().parent / "countries.json"


async def main() -> None:
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(SOURCE_URL, params={"format": "json", "per_page": "400"})
        resp.raise_for_status()
    _metadata, entries = resp.json()

    countries = {
        e["id"]: {"name": e["name"], "iso2": e["iso2Code"]}
        for e in entries
        if e["region"]["value"] != "Aggregates"
    }

    COUNTRIES_PATH.write_text(
        json.dumps(countries, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    )
    print(f"Wrote {len(countries)} countries to {COUNTRIES_PATH}")


if __name__ == "__main__":
    asyncio.run(main())

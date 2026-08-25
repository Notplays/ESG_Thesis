"""Fetch/curate scripts/regions.json — country groups by political bloc or
geographic classification.

Questions like "Europe except Spain" or "which EU country has the highest
X" need to know WHICH countries belong to each group — a World Bank
aggregate (scripts/fetch_countries.py) is only a pre-computed value, it
doesn't expose its members.

Three different data sources, mixed into one file for convenience but
never confused with each other:

1. **Political/economic blocs (POLITICAL_BLOCS)** — fixed treaty
   membership, no automated source (the World Bank doesn't expose "is an
   EU member" in its data). Hand-curated: EU (27), G7 (7), ASEAN (10),
   Mercosur (4 full members) — chosen because membership changes are rare,
   deliberate events (Brexit, Croatia joining the EU), not an ongoing
   maintenance burden.

   G20 and BRICS deliberately EXCLUDED: G20 includes seats that are BLOCS
   themselves (EU, African Union), not just countries, so an ISO3-only
   list would be misleading; BRICS has expanded twice just in 2024-2025
   with candidates still unconfirmed — unlike EU/G7/ASEAN, this is
   actively changing composition, and hardcoding it from memory risks
   presenting wrong data as fact. Same reasoning excludes OECD (38
   members) and the African Union (55 members) — too large to trust
   manual recall without a source to verify against.

2. **World Bank's own geographic classification (WB_REGION_LABELS)** —
   free from the same /v2/country endpoint used in fetch_countries.py
   (the `region` field). Broader than common intuition: "Europe & Central
   Asia" includes Turkey/Russia/Kazakhstan; there's no unified "AFRICA"
   group because the WB's own categories split it across Sub-Saharan
   Africa and a combined Middle-East/North-Africa region — inventing a
   unified group would misrepresent the source. "ASIA" is the one manual
   combination (East Asia & Pacific + South Asia, which the WB treats as
   two separate regions but a user saying "Asia" almost certainly means
   both).

3. **Income level (INCOME_LEVEL_LABELS)** — also free from /v2/country
   (the `incomeLevel` field), modeled as just another region
   (`country_scope="region"`) — no new mechanism needed, just more
   entries in regions.json. 4 real categories confirmed live
   (86+25+47+59=217, matching the real country total): High/Upper
   middle/Lower middle/Low income.

Run: uv run --env-file .env python -m scripts.fetch_regions
(needs COUNTRIES_PATH already populated — scripts/countries.json)
"""

import asyncio
import json
from pathlib import Path

import httpx

SOURCE_URL = "https://api.worldbank.org/v2/country"
COUNTRIES_PATH = Path(__file__).resolve().parent / "countries.json"
REGIONS_PATH = Path(__file__).resolve().parent / "regions.json"

POLITICAL_BLOCS = {
    "EU": {
        "name": "European Union",
        "name_pt": "União Europeia",
        "members": [
            "AUT",
            "BEL",
            "BGR",
            "HRV",
            "CYP",
            "CZE",
            "DNK",
            "EST",
            "FIN",
            "FRA",
            "DEU",
            "GRC",
            "HUN",
            "IRL",
            "ITA",
            "LVA",
            "LTU",
            "LUX",
            "MLT",
            "NLD",
            "POL",
            "PRT",
            "ROU",
            "SVK",
            "SVN",
            "ESP",
            "SWE",
        ],
    },
    "G7": {
        "name": "Group of Seven",
        "name_pt": "G7",
        "members": ["CAN", "FRA", "DEU", "ITA", "JPN", "GBR", "USA"],
    },
    "ASEAN": {
        "name": "Association of Southeast Asian Nations",
        "name_pt": "ASEAN",
        "members": [
            "BRN",
            "KHM",
            "IDN",
            "LAO",
            "MYS",
            "MMR",
            "PHL",
            "SGP",
            "THA",
            "VNM",
        ],
    },
    "MERCOSUL": {
        "name": "Mercosur (full members)",
        "name_pt": "Mercosul (membros plenos)",
        "members": ["ARG", "BRA", "PRY", "URY"],
    },
}

# WB region.value -> (key, EN name, PT name). "Asia" combines 2 WB regions
# (see module docstring) — the others map 1:1 to the API's `region` field.
WB_REGION_LABELS = {
    "Europe & Central Asia": (
        "WB_EUROPE_CENTRAL_ASIA",
        "Europe & Central Asia",
        "Europa e Ásia Central",
    ),
    "Latin America & Caribbean": (
        "WB_LATIN_AMERICA",
        "Latin America & Caribbean",
        "América Latina e Caraíbas",
    ),
    "Sub-Saharan Africa": ("WB_SUB_SAHARAN_AFRICA", "Sub-Saharan Africa", "África Subsariana"),
    "Middle East, North Africa, Afghanistan & Pakistan": (
        "WB_MENA_AFG_PAK",
        "Middle East, North Africa, Afghanistan & Pakistan",
        "Médio Oriente, Norte de África, Afeganistão e Paquistão",
    ),
    "North America": ("WB_NORTH_AMERICA", "North America", "América do Norte"),
}
ASIA_WB_REGIONS = {"East Asia & Pacific", "South Asia"}

# WB incomeLevel.id -> (key, EN name, PT name).
INCOME_LEVEL_LABELS = {
    "HIC": ("INCOME_HIGH", "High income", "Rendimento alto"),
    "UMC": ("INCOME_UPPER_MIDDLE", "Upper middle income", "Rendimento médio-alto"),
    "LMC": ("INCOME_LOWER_MIDDLE", "Lower middle income", "Rendimento médio-baixo"),
    "LIC": ("INCOME_LOW", "Low income", "Rendimento baixo"),
}


async def main() -> None:
    countries = json.loads(COUNTRIES_PATH.read_text())

    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(SOURCE_URL, params={"format": "json", "per_page": "400"})
        resp.raise_for_status()
    _metadata, entries = resp.json()

    by_wb_region: dict[str, list[str]] = {}
    by_income_level: dict[str, list[str]] = {}
    for e in entries:
        region_value = e["region"]["value"].strip()
        if region_value != "Aggregates" and e["id"] in countries:
            by_wb_region.setdefault(region_value, []).append(e["id"])
            by_income_level.setdefault(e["incomeLevel"]["id"], []).append(e["id"])

    regions = dict(POLITICAL_BLOCS)

    for wb_value, (key, name, name_pt) in WB_REGION_LABELS.items():
        regions[key] = {"name": name, "name_pt": name_pt, "members": sorted(by_wb_region[wb_value])}

    asia_members = [c for r in ASIA_WB_REGIONS for c in by_wb_region[r]]
    regions["ASIA"] = {"name": "Asia", "name_pt": "Ásia", "members": sorted(asia_members)}

    for income_id, (key, name, name_pt) in INCOME_LEVEL_LABELS.items():
        regions[key] = {
            "name": name,
            "name_pt": name_pt,
            "members": sorted(by_income_level.get(income_id, [])),
        }

    REGIONS_PATH.write_text(
        json.dumps(regions, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    )
    print(f"Wrote {len(regions)} groups to {REGIONS_PATH}")


if __name__ == "__main__":
    asyncio.run(main())

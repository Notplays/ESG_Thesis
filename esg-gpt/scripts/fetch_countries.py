"""Fetch the World Bank's country list into scripts/countries.json.

Produces a reference {code: {name, iso2, name_pt}} set for exact/fuzzy
country resolution (src/tools/resolution.py). iso2 is kept alongside the
name because users plausibly write 2-letter codes ("PT", "US") while the
World Bank's own id field is ISO3 only.

name_pt (via babel.Locale("pt").territories) was added after manual
testing showed Portuguese country names with no similarity to English
("Itália", "Alemanha", "Japão") never resolved via substring or fuzzy
matching. resolution.py indexes name_pt as both an exact alias and a fuzzy
variant, same as the English name/code/ISO2.

/v2/country mixes real countries with aggregates (regions, income groups,
"World") — `region.value == "Aggregates"` distinguishes them (295 total
entries, 217 real countries, 78 aggregates).

Questions like "world average" or "EU average" are technically lookups of
a single aggregate "country" — the World Bank pre-computes those values.
Only 4 of the 78 aggregates are included (AGGREGATE_CODES below): the ones
a user would plausibly name, as opposed to World Bank technical
classifications ("IBRD-only", etc.). Chosen to avoid colliding with real
countries under resolution.py's word-clustering (e.g. any aggregate
containing "Africa" would compete with "South Africa" as the same
mention) — confirmed to have no significant-word overlap with any of the
217 real countries.

name_pt for these 4 is manual (PT_NAMES below) — babel only covers "EU";
the others aren't real ISO-3166 codes (internal World Bank codes, e.g.
"ZJ" for Latin America & Caribbean), so babel doesn't recognize them.

Unlike esg_indicators.json (monthly drift check), country identity is
stable enough that no automated job is needed — run this by hand if it
ever matters.

Run: uv run python -m scripts.fetch_countries
"""

import asyncio
import json
from pathlib import Path

import httpx
from babel import Locale

SOURCE_URL = "https://api.worldbank.org/v2/country"
COUNTRIES_PATH = Path(__file__).resolve().parent / "countries.json"

# Curated subset of World Bank aggregates, verified to have no
# significant-word collision with any real country (see module docstring).
AGGREGATE_CODES = {"WLD", "EUU", "EMU", "LCN"}

# babel doesn't cover these (not real ISO-3166 codes) — manual translation.
PT_NAMES = {
    "WLD": "Mundo",
    "EUU": "União Europeia",
    "EMU": "Zona Euro",
    # Short name: "e Caraíbas" would fail literal matching (requires ALL
    # significant words, see _has_substring_match in resolution.py), and no
    # one says the full name.
    "LCN": "América Latina",
}


async def main() -> None:
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(SOURCE_URL, params={"format": "json", "per_page": "400"})
        resp.raise_for_status()
    _metadata, entries = resp.json()

    pt_names = Locale("pt").territories

    def include(e: dict) -> bool:
        return e["region"]["value"] != "Aggregates" or e["id"] in AGGREGATE_CODES

    countries = {
        e["id"]: {
            "name": e["name"].strip(),
            "iso2": e["iso2Code"],
            "name_pt": PT_NAMES.get(e["id"], pt_names.get(e["iso2Code"], e["name"].strip())),
            # The World Bank's own region and income-group aggregate codes (ECS, HIC…):
            # the peers the server compares a country with when a question asks
            # "is that high?" without naming a comparison (ADR 454).
            **(
                {"region": e["region"]["id"], "income": e["incomeLevel"]["id"]}
                if e["region"]["value"] != "Aggregates"
                else {}
            ),
        }
        for e in entries
        if include(e)
    }

    COUNTRIES_PATH.write_text(
        json.dumps(countries, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    )
    print(f"Wrote {len(countries)} countries to {COUNTRIES_PATH}")


if __name__ == "__main__":
    asyncio.run(main())

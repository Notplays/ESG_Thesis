"""Fetch land neighbours per country into scripts/neighbours.json.

Source: GeoNames countryInfo.txt (CC BY 4.0, https://www.geonames.org), whose
`neighbours` column lists each country's land borders as ISO2 codes. Mapped
to the World Bank's ISO3 codes through scripts/countries.json; a neighbour the
World Bank does not publish (Gibraltar, Western Sahara…) is dropped, because
the server could not fetch it anyway.

Used when a question compares a country with "its neighbours" (ADR 454): a
neighbour is a relation, not a place, so the country resolver could never
resolve the word itself — "neighbours" came back as Brunei, China and Curaçao.

Borders are stable: run by hand if it ever matters.

Run: uv run python -m scripts.fetch_neighbours
"""

import asyncio
import json
from pathlib import Path

import httpx

SOURCE_URL = "https://download.geonames.org/export/dump/countryInfo.txt"
HERE = Path(__file__).resolve().parent
COUNTRIES_PATH = HERE / "countries.json"
NEIGHBOURS_PATH = HERE / "neighbours.json"


def parse(text: str, iso3_by_iso2: dict[str, str]) -> dict[str, list[str]]:
    neighbours: dict[str, list[str]] = {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) < 18 or cols[0] not in iso3_by_iso2:
            continue
        codes = [iso3_by_iso2[c] for c in cols[17].split(",") if c in iso3_by_iso2]
        neighbours[iso3_by_iso2[cols[0]]] = sorted(codes)
    return neighbours


async def main() -> None:
    countries: dict[str, dict] = json.loads(COUNTRIES_PATH.read_text())
    iso3_by_iso2 = {e["iso2"]: code for code, e in countries.items() if e.get("region")}
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.get(SOURCE_URL)
        resp.raise_for_status()
    neighbours = parse(resp.text, iso3_by_iso2)
    NEIGHBOURS_PATH.write_text(json.dumps(neighbours, indent=1, sort_keys=True) + "\n")
    print(f"Wrote neighbours for {len(neighbours)} countries to {NEIGHBOURS_PATH}")


if __name__ == "__main__":
    asyncio.run(main())

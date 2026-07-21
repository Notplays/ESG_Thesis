"""Fetch the World Bank's country list into scripts/countries.json.

Fase 2.5 (IMPLEMENTATION_PLAN.md item 5, cascata híbrida) needs a
reference {code: {name, iso2, name_pt}} set to resolve country_code
exact/fuzzy against (src/tools/resolution.py) — same "not invented,
fetched live" precedent as scripts/esg_indicators.json. iso2 é mantido a
par do nome porque os utilizadores plausivelmente escrevem códigos de 2
letras ("PT", "US") e o próprio campo id do World Bank é só ISO3 (skill
worldbank-api).

name_pt (via babel.Locale("pt").territories) foi adicionado depois de um
teste manual com 40 perguntas variadas (ver chat/ADR) mostrar que nomes de
país em português sem semelhança com o inglês — "Itália", "Alemanha",
"Japão" — não resolviam de forma nenhuma: nem por substring nem por fuzzy
(que é ruído quase aleatório entre strings tão diferentes). resolution.py
indexa name_pt como mais um alias exato E mais uma variante a considerar
no fuzzy/substring, exatamente como já fazia com nome EN/código/ISO2.

/v2/country mistura países reais com agregados (regiões, grupos de
rendimento, "World") — region.value == "Aggregates" distingue-os
claramente (confirmado ao vivo: 295 entradas totais, 217 países reais).

Ao contrário de esg_indicators.json (drift check mensal, .github/
workflows/indicator-drift.yml — ADR 7), a identidade de país é estável o
suficiente para não justificar um job automático: reconhecimentos ou
mudanças de nome são eventos raros e deliberados, não uma cadência de
manutenção. Corre-se este script à mão se isso alguma vez importar.

Run: uv run python -m scripts.fetch_countries
"""

import asyncio
import json
from pathlib import Path

import httpx
from babel import Locale

SOURCE_URL = "https://api.worldbank.org/v2/country"
COUNTRIES_PATH = Path(__file__).resolve().parent / "countries.json"


async def main() -> None:
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(SOURCE_URL, params={"format": "json", "per_page": "400"})
        resp.raise_for_status()
    _metadata, entries = resp.json()

    pt_names = Locale("pt").territories

    countries = {
        e["id"]: {
            "name": e["name"],
            "iso2": e["iso2Code"],
            "name_pt": pt_names.get(e["iso2Code"], e["name"]),
        }
        for e in entries
        if e["region"]["value"] != "Aggregates"
    }

    COUNTRIES_PATH.write_text(
        json.dumps(countries, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    )
    print(f"Wrote {len(countries)} countries to {COUNTRIES_PATH}")


if __name__ == "__main__":
    asyncio.run(main())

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
claramente (confirmado ao vivo: 295 entradas totais, 217 países reais, 78
agregados).

ADR 17/18 (docs/decisions.md): perguntas como "média mundial" ou "média da
União Europeia" são, tecnicamente, lookups de um único país-agregado — o
World Bank já pré-calcula esses valores, só não estavam no catálogo. Dos
78 agregados, só 4 são incluídos aqui (AGGREGATE_CODES abaixo) — os que um
utilizador diria em vez de classificações técnicas do World Bank
("IBRD-only", "IFC classification", "excluding high income" — haveria
~10-15 variantes sobrepostas SÓ para "Latin America", por exemplo).

Verificado ao vivo (significant words de cada candidato, resolution.py)
antes de escolher os 4: qualquer agregado com "Africa"/"África" no nome
(Sub-Saharan Africa, Middle East & North Africa) colide com "South
Africa"/"África do Sul" já no catálogo — o clustering por palavra
partilhada do ADR 12 juntaria os dois como candidatos concorrentes da
MESMA menção, quebrando a resolução de "África do Sul" sozinha. Do mesmo
modo, qualquer agregado com "South"/"Central"/"North" no nome reabre o
tipo de colisão já aceite como limitação no ADR 13 (Coreia Sul/Norte). Os
4 escolhidos (World, European Union, Euro area, Latin America &
Caribbean) foram confirmados SEM overlap de significant_words com
nenhum dos 217 países reais.

name_pt destes 4 é manual (PT_NAMES abaixo) — babel.Locale("pt").
territories só cobre "EU" (União Europeia); os outros não são códigos
ISO-3166 reais (são códigos internos do World Bank, ex. "ZJ" para Latin
America & Caribbean), babel não os reconhece.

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

# ADR 17/18 — subconjunto curado de agregados do World Bank, verificado
# sem colisão de significant_words com nenhum país real (ver docstring).
AGGREGATE_CODES = {"WLD", "EUU", "EMU", "LCN"}

# babel não cobre estes (não são ISO-3166 reais) — tradução manual.
PT_NAMES = {
    "WLD": "Mundo",
    "EUU": "União Europeia",
    "EMU": "Zona Euro",
    "LCN": "América Latina",  # nome curto: "e Caraíbas" falha o match
    # literal (exige TODAS as palavras significativas — ver
    # _has_substring_match, resolution.py), e ninguém diz o nome
    # completo — confirmado ao vivo, ver ADR 17/18.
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

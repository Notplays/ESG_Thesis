"""Fetch/curate scripts/regions.json — grupos de países por bloco político
ou classificação geográfica.

ADR 20 (docs/decisions.md): "Europa exceto Espanha" ou "países da UE com
maior indicador" precisam de saber QUAIS países pertencem a cada grupo —
o agregado do World Bank (scripts/fetch_countries.py, ADR 19) é só um
valor pré-calculado, não sabe os seus membros. Este ficheiro é consumido
por Query Planning/Structured Retrieval quando essa peça for construída
(ainda não está — ver ADR 20, "deliberadamente não implementado ainda").

Duas origens de dados DIFERENTES, misturadas neste ficheiro por
conveniência (um único regions.json), nunca confundidas entre si:

1. **Blocos políticos/económicos (POLITICAL_BLOCS abaixo)** — composição
   fixa por tratado/adesão formal, SEM fonte automática (o World Bank não
   expõe "é membro da UE"/"é membro do G7" nos seus dados). Hardcoded à
   mão, mesmo argumento do módulo de país (fetch_countries.py) sobre
   identidade estável: mudanças são eventos raros e deliberados (Brexit,
   adesão da Croácia à UE em 2013), não uma cadência de manutenção.
   Confiança alta e estável: EU (27), G7 (7), ASEAN (10), Mercosul (4
   membros plenos).

   G20 deliberadamente EXCLUÍDO: tem assentos que são BLOCOS (União
   Europeia, União Africana desde 2023), não só países — uma lista de só
   códigos ISO3 ficaria incompleta/enganosa em vez de precisa. BRICS
   também excluído: expandiu 2x só em 2024-2025 (Egito, Etiópia, Irão,
   EAU, candidatos com estatuto ainda a confirmar) — ao contrário da
   UE/G7/ASEAN, isto NÃO é "mudança rara e deliberada", é composição
   ativamente a mudar; hardcode de memória arriscaria dados errados
   apresentados como factuais. Idem OCDE (38 membros) e União Africana
   (55 membros) — listas grandes demais para confiar em recall manual sem
   uma fonte a verificar contra. Todos ficam de fora até haver uma fonte
   fetched (não hardcoded) ou uma forma de representar assentos por
   bloco, não só por país.

2. **Classificação geográfica operacional do World Bank
   (WB_GEOGRAPHIC_GROUPS abaixo)** — vem de graça do MESMO /v2/country já
   usado em fetch_countries.py (campo `region` por país real, nunca
   guardado até agora). Mais larga que a intuição comum: "Europe &
   Central Asia" inclui Turquia/Rússia/Cazaquistão, "Middle East, North
   Africa, Afghanistan & Pakistan" mistura Médio Oriente com Norte de
   África E dois países que não são nenhum dos dois — por isso NÃO existe
   aqui um grupo "AFRICA" unificado (o WB não separa Norte de África do
   Médio Oriente nessa categoria; fingir que existe seria pior que não
   ter). "ASIA" é a única combinação manual: East Asia & Pacific + South
   Asia (WB trata como 2 regiões separadas; um utilizador que diz "Ásia"
   quase certamente quer as duas juntas).

3. **Grupo de rendimento (INCOME_LEVEL_LABELS abaixo, ADR 36) —**
   também vem de graça do MESMO /v2/country (campo `incomeLevel` por
   país real) — pedido direto do utilizador depois de reparar que a
   folha `Metadata` do xlsx fonte (docs/thesis/esgdata_download-2026-05-
   01.xlsx) tinha "Income group"/"Climate classification" por país.
   Só "Income group" foi implementado — bate 1:1 com `incomeLevel`,
   fetched ao vivo, nunca desatualizado. "Climate classification" NÃO
   está em nenhum endpoint do World Bank (confirmado ao vivo) — só
   existe nessa folha estática, sem fonte para manter atualizada; fora
   de âmbito, não implementado. 4 categorias reais confirmadas ao vivo
   (86+25+47+59=217, bate com o total de países reais): High/Upper
   middle/Lower middle/Low income — nenhum país real "Not classified".
   Modelado exatamente como um "region" a mais (mesmo mecanismo do ADR
   18/20/24 — country_scope="region" — sem código novo em Query
   Planning/Structured Retrieval, só mais entradas em regions.json e o
   Supervisor a reconhecer a frase).

Run: uv run --env-file .env python -m scripts.fetch_regions
(precisa do COUNTRIES_PATH já preenchido — scripts/countries.json)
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
            "AUT", "BEL", "BGR", "HRV", "CYP", "CZE", "DNK", "EST", "FIN", "FRA",
            "DEU", "GRC", "HUN", "IRL", "ITA", "LVA", "LTU", "LUX", "MLT", "NLD",
            "POL", "PRT", "ROU", "SVK", "SVN", "ESP", "SWE",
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
            "BRN", "KHM", "IDN", "LAO", "MYS", "MMR", "PHL", "SGP", "THA", "VNM",
        ],
    },
    "MERCOSUL": {
        "name": "Mercosur (full members)",
        "name_pt": "Mercosul (membros plenos)",
        "members": ["ARG", "BRA", "PRY", "URY"],
    },
}

# WB region.value -> (chave, nome EN, nome PT). "Asia" combina 2 regiões
# WB (ver docstring) — as outras são 1:1 com o campo `region` da API.
WB_REGION_LABELS = {
    "Europe & Central Asia": ("WB_EUROPE_CENTRAL_ASIA", "Europe & Central Asia", "Europa e Ásia Central"),
    "Latin America & Caribbean": ("WB_LATIN_AMERICA", "Latin America & Caribbean", "América Latina e Caraíbas"),
    "Sub-Saharan Africa": ("WB_SUB_SAHARAN_AFRICA", "Sub-Saharan Africa", "África Subsariana"),
    "Middle East, North Africa, Afghanistan & Pakistan": (
        "WB_MENA_AFG_PAK",
        "Middle East, North Africa, Afghanistan & Pakistan",
        "Médio Oriente, Norte de África, Afeganistão e Paquistão",
    ),
    "North America": ("WB_NORTH_AMERICA", "North America", "América do Norte"),
}
ASIA_WB_REGIONS = {"East Asia & Pacific", "South Asia"}

# ADR 36 (docs/decisions.md): WB incomeLevel.id -> (chave, nome EN, nome
# PT) — 4 categorias reais confirmadas ao vivo, nenhum país real "Not
# classified" (ver docstring do módulo).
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

    REGIONS_PATH.write_text(json.dumps(regions, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
    print(f"Wrote {len(regions)} groups to {REGIONS_PATH}")


if __name__ == "__main__":
    asyncio.run(main())

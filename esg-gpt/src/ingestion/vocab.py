"""Controlled vocabulary for chunk metadata. Fase 4 (ADR 123).

country/theme metadata come ONLY from here — never free-text (see
src/ingestion/CLAUDE.md, stage "Enrich"). A metadata value that is not in
this vocabulary makes filtering silently incomplete: the chunk is indexed,
retrievable by vector similarity, and invisible to every metadata filter.

The two fields are validated for DIFFERENT reasons, so they are built
differently:

- THEMES is a CLOSED, small set. It is the axis the corpus is curated along
  (proposal §3.2), and coverage is deliberately uneven — the Knowledge Mode
  (§5.2) is only measurable if some themes have no corpus coverage at all.
  A closed set is what lets us state which themes those are.

- COUNTRIES is the full authoritative ISO3 list, not a hand-picked subset.
  Validation here catches an invented or mistyped code, which is the actual
  failure this stage exists to prevent. WHICH countries end up in the corpus
  is a curation decision recorded in data/corpus/manifest.yaml — encoding it
  here would mean editing source code to add a document.

Why the themes are not the World Bank API's `topics` field: measured against
our 80 indicators, that taxonomy does not fit. It has no Governance topic at
all — all six WGI indicators come back with empty topics, as do the physical
climate indicators (Heat Index, SPEI, Land Surface Temperature) — and it
mixes in non-ESG operational categories such as "Aid Effectiveness". It
describes WDI data organisation, not the E/S/G pillars this corpus indexes.
"""

from src.tools.resolution import iso3_codes

# E/S/G pillar -> themes. Derived from the 80 indicators actually in
# indicator_catalog, so every theme has data behind it (ADR 123).
THEMES_BY_PILLAR: dict[str, list[str]] = {
    "environment": [
        "emissions",  # EN.GHG.* — GHG, CO2, CH4, N2O, LULUCF
        "energy",  # EG.* — access, intensity, renewables, fossil dependence
        "land_and_biodiversity",  # AG.LND.*, ER.PTD.*, EN.MAM.THRD.NO
        "water_resources",  # ER.H2O.*, EN.H2O.BDYS.ZS
        "climate_exposure",  # EN.CLC.* — degree days, heat index, SPEI, coast
        "air_pollution",  # EN.ATM.PM25.MC.M3
        "natural_capital_depletion",  # NY.ADJ.* — adjusted savings
    ],
    "social": [
        "education",  # SE.*
        "health_and_nutrition",  # SH.*, SN.ITK.DEFC.ZS, SP.DYN.LE00.IN
        "poverty_and_inequality",  # SI.*
        "labour",  # SL.*
        "gender",  # SG.GEN.PARL.ZS, SL.*.FE.*, SP.DYN.TFRT.IN
        "basic_services",  # SH.H2O.SMDW.ZS, SH.STA.SMSS.ZS, EG.CFT.ACCS.ZS
        "demography_and_migration",  # SP.POP.*, SM.POP.NETM, EN.POP.DNST
        "human_rights",  # SD.ESR.PERF.XQ
    ],
    "governance": [
        "institutional_quality",  # WGI: GE, RQ, RL, CC
        "political_stability_and_voice",  # WGI: PV, VA
        "innovation_and_connectivity",  # GB.XPD.RSDV, IP.*, IT.NET.USER.ZS
    ],
}

THEMES: list[str] = [tema for temas in THEMES_BY_PILLAR.values() for tema in temas]

# Cross-cutting documents (a WDR chapter, an SDG Atlas section) are tagged
# "multi" rather than forced into one theme — the same escape hatch the
# `country` field already has for non-country-specific publications.
MULTI = "multi"


def pillar_of(theme: str) -> str | None:
    """E/S/G pillar a theme belongs to, or None if the theme is unknown."""
    for pilar, temas in THEMES_BY_PILLAR.items():
        if theme in temas:
            return pilar
    return None


COUNTRIES: list[str] = iso3_codes()

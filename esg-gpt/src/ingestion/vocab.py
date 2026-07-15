"""Controlled vocabulary for chunk metadata. Fase 4 (IMPLEMENTATION_PLAN.md).

country/theme metadata come ONLY from here — never free-text (see
src/ingestion/CLAUDE.md, stage "Enrich"). Populate from the World Bank
Sovereign ESG Data Portal's 17 themes and the corpus's country coverage.
"""

THEMES: list[str] = []  # TODO: Fase 4 — the 17 ESG themes
COUNTRIES: list[str] = []  # TODO: Fase 4 — ISO codes covered by the corpus

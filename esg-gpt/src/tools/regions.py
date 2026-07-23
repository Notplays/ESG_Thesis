"""Loader for scripts/regions.json — grupos de países por bloco político ou
classificação geográfica (ADR 20/24, docs/decisions.md). Espelha o padrão de
_load_countries em src/tools/resolution.py: ficheiro estático, cache em
memória a nível de módulo.

Consumido por Supervisor (lista de códigos/nomes disponíveis, injetada no
prompt para o LLM escolher region_code — ver ADR 24 ponto 1) e Query
Planning/Structured Retrieval (membros do grupo, para a busca em lote).
"""

import json
from pathlib import Path

REGIONS_PATH = Path(__file__).resolve().parent.parent.parent / "scripts" / "regions.json"

_regions_cache: dict[str, dict] | None = None


def _load_regions() -> dict[str, dict]:
    global _regions_cache
    if _regions_cache is None:
        _regions_cache = json.loads(REGIONS_PATH.read_text())
    return _regions_cache


def available_regions() -> list[tuple[str, str, str]]:
    """[(code, name, name_pt), ...] — para listar no prompt do Supervisor."""
    return [(code, r["name"], r["name_pt"]) for code, r in sorted(_load_regions().items())]


def get_region_members(region_code: str, *, exclude: set[str] | None = None) -> list[str]:
    """Códigos ISO3 dos membros de region_code, menos os excluídos.
    KeyError se region_code não existir — chamador (Structured Retrieval)
    só chega aqui depois do Supervisor escolher um código válido."""
    members = _load_regions()[region_code]["members"]
    if not exclude:
        return list(members)
    return [code for code in members if code not in exclude]

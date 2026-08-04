"""Loader for scripts/regions.json — country groups by political bloc or
geographic classification. Same pattern as _load_countries in
src/tools/resolution.py: static file, module-level in-memory cache.

Consumed by the agent's `list_regions`/`fetch_region_membership` tools
(src/agents/tools_registry.py).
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
    """[(code, name, name_pt), ...] for the agent to choose from."""
    return [(code, r["name"], r["name_pt"]) for code, r in sorted(_load_regions().items())]


def get_region_members(region_code: str, *, exclude: set[str] | None = None) -> list[str]:
    """ISO3 codes of region_code's members, minus excluded ones. Raises
    KeyError if region_code doesn't exist — callers should validate with
    is_valid_region_code first."""
    members = _load_regions()[region_code]["members"]
    if not exclude:
        return list(members)
    return [code for code in members if code not in exclude]


def is_valid_region_code(region_code: str | None) -> bool:
    """The agent is instructed to only pick region_code from
    available_regions(), never invent one — but that's a prompt-level
    instruction, not a structural guarantee. Callers must validate here
    before assuming the code exists, so an invented code becomes a
    clarification, never an unhandled KeyError."""
    return region_code is not None and region_code in _load_regions()

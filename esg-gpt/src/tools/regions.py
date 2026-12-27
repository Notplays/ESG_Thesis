"""Loader for scripts/regions.json — country groups by political bloc or
geographic classification. Same pattern as _load_countries in
src/tools/resolution.py: static file, module-level in-memory cache.

Consumed by the agent's `list_regions`/`fetch_region_membership` tools
(src/agents/tools_registry.py).
"""

import json
import re
import unicodedata
from difflib import SequenceMatcher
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


def resolve_region(query: str, *, top_k: int = 3) -> list[tuple[str, str, float]]:
    """As regiões que mais se parecem com `query`, por (código, nome, pontuação).

    Existe porque o resolvedor de PAÍSES casa qualquer coisa contra 221 nomes e
    nunca diz "isto não é um país". Medido ao vivo (ADR 235): "alto rendimento"
    devolvia Índia 0.833, Arménia 0.75 e Malta — e o Banco Mundial tem
    `INCOME_HIGH` precisamente para isso.

    A separação é nítida: um país real pontua 0.92–1.0 contra os seus próprios
    nomes, um grupo pontua 0.67–0.83 — ruído difuso. É essa distância que o
    chamador usa, não um limiar sobre as regiões.

    Só `name` e `name_pt`: as regiões não vêm do CLDR como os países, pelo que
    uma pergunta noutra língua não casa aqui. Declarado, não escondido — a rede
    é o `list_regions`, que o modelo pode sempre chamar.
    """
    alvo = _sem_acentos(query).lower().strip()
    palavra = re.compile(rf"\b{re.escape(alvo)}\b") if alvo else None

    def _pontua(nome: str) -> float:
        nome = _sem_acentos(nome).lower()
        # "Africa" inside "Sub-Saharan Africa" is a ratio of 0.5, below any sensible
        # floor, and the country resolver offered the Central African Republic and
        # South Africa instead (simulated, 2026-12-23). A whole word of the group's
        # name counts as resembling it.
        contida = 0.7 if palavra and palavra.search(nome) else 0.0
        return max(SequenceMatcher(None, alvo, nome).ratio(), contida)

    pontuadas = [
        (
            codigo,
            dados["name"],
            max(_pontua(nome) for nome in (dados["name"], dados.get("name_pt") or dados["name"])),
        )
        for codigo, dados in _load_regions().items()
    ]
    pontuadas.sort(key=lambda r: r[2], reverse=True)
    return pontuadas[:top_k]


def _sem_acentos(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )

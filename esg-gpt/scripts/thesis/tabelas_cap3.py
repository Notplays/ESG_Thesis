"""Chapter 3 tables: dataset composition, coverage, prompts per condition, indicators used.

Run (from esg-gpt/):
    uv run --no-sync --env-file .env python -m scripts.thesis.tabelas_cap3 \
        > docs/thesis/tabelas_cap3.md
"""

import asyncio
import collections
import json
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select

from src.api.db import get_session_factory
from src.models.db import IndicatorCatalog

ROOT = Path(__file__).resolve().parents[2]
DATASETS = {
    "Desenvolvimento (golden)": ROOT / "evals/golden_dataset.yaml",
    "Retido 1 (desenvolvimento desde a ADR 367)": ROOT / "evals/retido1_dataset.yaml",
    "Retido 2 (teste)": ROOT / "evals/retido2_dataset.yaml",
}
RUNS = ROOT / "evals/runs/fase7/condicoes"
CONDITIONS = {
    "C0": "isolado_397",
    "C1": "C1_ctx220",
    "C1b": "C1b_ctx220",
    "C2": "sem_verificador_final",
    "C3": "completo_final",
}


def _cases(path: Path) -> list[dict[str, Any]]:
    data = yaml.safe_load(path.read_text())
    return data.get("cases", data) if isinstance(data, dict) else data


def _codes(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v) for v in value]
    return [v.strip() for v in str(value).split(",") if v.strip()]


def _family(case: dict[str, Any]) -> str:
    return str(case.get("type") or case.get("category") or "?")


def composition(cases_by_set: dict[str, list[dict[str, Any]]]) -> str:
    families = sorted({_family(c) for cs in cases_by_set.values() for c in cs})
    locales = sorted({str(c.get("locale")) for cs in cases_by_set.values() for c in cs})
    head = ["Conjunto", "n", *families, *locales]
    rows = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for name, cs in cases_by_set.items():
        fam = collections.Counter(_family(c) for c in cs)
        loc = collections.Counter(str(c.get("locale")) for c in cs)
        cells = [name, str(len(cs)), *(str(fam[f]) for f in families)]
        cells += [str(loc[x]) for x in locales]
        rows.append("| " + " | ".join(cells) + " |")
    return "\n".join(rows)


def _points(case: dict[str, Any]) -> list[tuple[str, str, int | None]]:
    """(indicator, country, year) of a numeric case: lookups name them, derivations list inputs."""
    pts: list[tuple[str, str, int | None]] = []
    for ind, by_country in (case.get("inputs") or {}).items():
        for country, by_year in (by_country or {}).items():
            for year in by_year or {}:
                pts.append((str(ind), str(country), int(year)))
    years = [int(v["year"]) for v in case.get("expected_values") or [] if isinstance(v, dict)]
    for ind in _codes(case.get("indicator_code")):
        for country in _codes(case.get("country_code")):
            pts += [(ind, country, y) for y in years] or [(ind, country, None)]
    return pts


def coverage(cases_by_set: dict[str, list[dict[str, Any]]]) -> str:
    out = []
    for name, cs in cases_by_set.items():
        numeric = [c for c in cs if _points(c)]
        pts = [p for c in numeric for p in _points(c)]
        cases_per_country = collections.Counter(
            country for c in numeric for country in {p[1] for p in _points(c)}
        )
        years = [p[2] for p in pts if p[2] is not None]
        span = f"{min(years)}–{max(years)}" if years else "—"
        ranked = sorted(cases_per_country.items(), key=lambda kv: (-kv[1], kv[0]))
        out.append(
            f"**{name}**: {len(numeric)} casos numéricos, {len(cases_per_country)} países, "
            f"{len({p[0] for p in pts})} indicadores, anos {span}.\n\n"
            "Países (casos): " + ", ".join(f"{k} ({v})" for k, v in ranked) + "\n"
        )
    return "\n".join(out)


def _walk_prompts(obj: Any, agg: dict[str, collections.Counter]) -> None:
    if isinstance(obj, dict):
        pv = obj.get("prompt_versions")
        if isinstance(pv, dict):
            for agent, version in pv.items():
                agg[agent][version] += 1
        for v in obj.values():
            _walk_prompts(v, agg)
    elif isinstance(obj, list):
        for v in obj:
            _walk_prompts(v, agg)


def prompts() -> str:
    rows = ["| Condição | Corrida | Agente: prompt:versão (respostas) |", "|---|---|---|"]
    for cond, folder in CONDITIONS.items():
        agg: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
        for f in sorted((RUNS / folder).glob("retido*.json")):
            if f.name.endswith(".meta.json") or ".part" in f.name:
                continue
            _walk_prompts(json.loads(f.read_text()), agg)
        cell = (
            "; ".join(
                f"{agent}: " + ", ".join(f"`{v}` ({n})" for v, n in versions.items())
                for agent, versions in sorted(agg.items())
            )
            or "nenhum prompt do sistema (o LLM sozinho)"
        )
        rows.append(f"| {cond} | `{folder}/` | {cell} |")
    return "\n".join(rows)


async def indicators(codes: set[str]) -> str:
    async with get_session_factory()() as session:
        result = await session.execute(
            select(IndicatorCatalog).where(IndicatorCatalog.indicator_code.in_(sorted(codes)))
        )
        found = {r.indicator_code: r for r in result.scalars()}
    rows = [
        "| Código | Nome | Unidade (do nome) | Fonte | Periodicidade |",
        "|---|---|---|---|---|",
    ]
    for code in sorted(codes):
        r = found.get(code)
        if r is None:
            rows.append(f"| `{code}` | (fora do catálogo) | | | |")
            continue
        source = (r.source_organization or "").replace("\n", " ").replace("|", "/")
        if len(source) > 90:
            source = source[:87] + "…"
        unit = r.unit or (r.name.rsplit("(", 1)[1].rstrip(")") if "(" in r.name else "—")
        rows.append(f"| `{code}` | {r.name} | {unit} | {source or '—'} | {r.periodicity or '—'} |")
    return "\n".join(rows)


async def main() -> None:
    cases_by_set = {name: _cases(path) for name, path in DATASETS.items()}
    codes = {p[0] for cs in cases_by_set.values() for c in cs for p in _points(c)}
    codes |= {
        i for cs in cases_by_set.values() for c in cs for i in _codes(c.get("indicator_code"))
    }
    print("# Tabelas do Capítulo 3 (geradas por `scripts/thesis/tabelas_cap3.py`)\n")
    print("## 1. Composição dos conjuntos (família e língua)\n")
    print(composition(cases_by_set) + "\n")
    print("## 2. Cobertura por país, indicador e ano\n")
    print(coverage(cases_by_set))
    print("## 3. Prompts usados em cada condição (lidos dos registos das corridas)\n")
    print(prompts() + "\n")
    print(f"## 4. Indicadores usados nos conjuntos ({len(codes)})\n")
    print(await indicators(codes))


if __name__ == "__main__":
    asyncio.run(main())

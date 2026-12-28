"""Builds the TEST set from the approved questions (evals/teste_perguntas.json).

The questions were written by a separate agent (evals/teste_perguntas.md) and approved
by the author on 2026-12-27. Reference values are read again from the World Bank API with
plain httpx, never through `src/tools/worldbank.py`, and the arithmetic is done here.
Gold passages come from `evals/gold_chunks_teste.json` when it exists.

RULE: runs once on a frozen system, and nothing is corrected because of it.

    uv run python -m scripts.thesis.build_teste_dataset [teste2]
"""

import asyncio
import importlib.util
import json
import math
import pathlib
import sys

import httpx

RAIZ = pathlib.Path(__file__).resolve().parent
PERGUNTAS = pathlib.Path("evals/teste_perguntas.json")
OURO = pathlib.Path("evals/gold_chunks_teste.json")
OUT = pathlib.Path("evals/teste_dataset.yaml")

_spec = importlib.util.spec_from_file_location(
    "build_golden_dataset", RAIZ / "build_golden_dataset.py"
)
_G = importlib.util.module_from_spec(_spec)
sys.modules["build_golden_dataset"] = _G
_spec.loader.exec_module(_G)

_CALCULO = ["compute", "run_analysis"]
# Readable units: t per km2 and articles per million from Mt and units, etc.
ESCALA = {"HD4-13": 1e6, "HD4-14": 1e9, "HD4-15": 1e6, "HD4-16": 1e5}
SELECOES = {"year_of_max", "year_of_min", "highest_among", "lowest_among"}


def resposta(q: dict, series: list[dict[int, float]]) -> dict:
    """The expected fields of one calculation question, from the values themselves."""
    op, a = q["operation"], series[0]
    de, para = min(a), max(a)
    unico = [next(iter(s.values())) for s in series]
    if op == "percentage_change":
        return {"expected_value": (a[para] / a[de] - 1) * 100, "unit": "percent_change"}
    if op == "average":
        return {"expected_value": math.fsum(a.values()) / len(a)}
    if op == "ratio":
        return {"expected_value": unico[0] / unico[1]}
    if op == "cagr":
        taxa = ((a[para] / a[de]) ** (1 / (para - de)) - 1) * 100
        return {"expected_value": taxa, "unit": "percent_per_year_cagr"}
    if op == "pp_difference_over_time":
        return {"expected_value": a[para] - a[de], "unit": "percentage_points"}
    if op == "pp_difference_between_countries":
        return {"expected_value": abs(unico[0] - unico[1]), "unit": "percentage_points"}
    if op.startswith("normalisation_"):
        return {
            "expected_value": unico[0] * (q.get("scale") or ESCALA[q["id"]]) / unico[1],
            "unit": q["unit"],
            "requires_denominator": q["inputs"][1]["indicator"],
        }
    if op in ("year_of_max", "year_of_min"):
        ano = (max if op == "year_of_max" else min)(a, key=a.get)
        return {
            "expected_answer": ano,
            "answer_is_a_year": True,
            "expected_value_of_that_year": a[ano],
        }
    if op in ("highest_among", "lowest_among"):
        escolha = (max if op == "highest_among" else min)(range(len(unico)), key=unico.__getitem__)
        return {"expected_answer": q["inputs"][escolha]["country"]}
    raise ValueError(op)


async def caso(q: dict, cliente: httpx.AsyncClient, ouro: dict[str, list[str]]) -> dict:
    base = {"id": q["id"], "question": q["question"], "locale": q["language"]}
    if q["type"] == "lookup":
        serie = await _G.serie(cliente, q["indicator"], q["country"])
        ano = int(q["year"]) if q["year_in_question"] else max(serie)
        return {
            **base,
            "type": "lookup",
            "category": "normal",
            "indicator_code": q["indicator"],
            "country_code": q["country"],
            "expected_values": [{"year": ano, "value": serie[ano]}],
            "latest_year_expected": not q["year_in_question"],
            "expected_status": ["verified"],
            "expected_regime": "numeric",
            "expected_tools": ["resolve_indicators_in_question", "fetch_indicator_data"],
            "series_years": [min(serie), max(serie)],
        }
    if q["type"] == "derived":
        series, entradas = [], {}
        for i in q["inputs"]:
            serie = await _G.serie(cliente, i["indicator"], i["country"])
            valores = {int(ano): serie[int(ano)] for ano in i["years"]}
            series.append(valores)
            entradas.setdefault(i["indicator"], {})[i["country"]] = {
                str(ano): v for ano, v in valores.items()
            }
        campos = resposta(q, series)
        ferramentas: list = ["fetch_indicator_data"]
        if "requires_denominator" in campos:
            ferramentas.append("fetch_denominator")
        if q["operation"] not in SELECOES:
            ferramentas.append(_CALCULO)
        if len(entradas) == 1:
            campos["indicator_code"] = q["inputs"][0]["indicator"]
        return {
            **base,
            "type": "derived_analysis",
            "category": "normal",
            "expected_status": ["verified"],
            "expected_regime": "numeric",
            **campos,
            "inputs": entradas,
            "expected_tools": ferramentas,
        }
    campos = {
        **base,
        "type": "interpretive",
        "category": "normal",
        "expected_tools": ["search_esg_documents"],
        "expected_regime": "grounded",
        "expected_documents": [f"{r}.pdf" for r in q["reports"]],
    }
    if ouro.get(q["id"]):
        campos["gold_chunks"] = ouro[q["id"]]
    return campos


async def main() -> None:
    nome = sys.argv[1] if len(sys.argv) > 1 else "teste"
    origem = PERGUNTAS.with_name(f"{nome}_perguntas.json")
    saida = OUT.with_name(f"{nome}_dataset.yaml")
    perguntas = json.loads(origem.read_text())
    ouro = json.loads(OURO.read_text()) if OURO.exists() else {}
    async with httpx.AsyncClient(timeout=60.0) as cliente:
        casos = [await caso(q, cliente, ouro) for q in perguntas]
    para = (
        "(2026-12-27): 55 unseen questions for H1, H2 and H3"
        if nome == "teste"
        else "2 (2026-12-28): 40 unseen calculation questions for H1 (ADR 467)"
    )
    cabecalho = f"""# TEST set {para}.
#
# GENERATED by scripts/thesis/build_teste_dataset.py from {origem}.
#
# RULE: IT RUNS ONCE ON A FROZEN SYSTEM, AND NOTHING IS CORRECTED BECAUSE OF IT.

cases:
"""
    saida.write_text(cabecalho + _G._yaml(casos, 1) + "\n")
    print(
        f"{saida}: {len(casos)} cases, {sum('gold_chunks' in c for c in casos)} with gold passages"
    )


if __name__ == "__main__":
    asyncio.run(main())

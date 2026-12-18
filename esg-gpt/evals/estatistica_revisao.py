"""H1 as the supervisor's nested ladder C0 → C1 → C2 → C3 (revision 2026-12).

Same statistics as `evals/estatistica.py` (ADR 382): the case is the unit,
majority of 3 runs, exact McNemar, bootstrap CI, Holm on the main metrics of
the H1 family. Only the comparisons change: one variable per step.

    C0 isolado (no data) → C1 data, no sandbox, no verifier   (H1a, numericos_H1)
    C1 → C2 + sandbox, no verifier                            (H1b, derivadas_H1b)
    C2 → C3 + verifier (completo)                             (H1c, numericos_H1)
"""

import argparse
import json
import pathlib
from collections.abc import Callable

import yaml

from evals import estatistica as e
from evals.runner import Observacao, numero_certo

_D = "evals/runs/fase7/condicoes"
# C1 and C1b were rerun on 2026-12-18 (`*_ctx220/`) with the prompt versions of 1a5247d.
# The first runs (`C1_revisao/`, `C1b_revisao/`) read the active prompt from the shared DB
# and got contextualizer 2.25.0 instead of the 2.20.0 that C2/C3 used (checklist_cap3 A14).
CONDICOES = {
    "C0": ["isolado_397"],
    "C1": ["C1_ctx220"],
    "C1b": ["C1b_ctx220"],
    "C2": ["sem_verificador_final", "sem_verificador_complemento"],
    "C3": ["completo_final"],
}


# C0/C2/C3 ran on 2026-12-06/07, C1/C1b on 2026-12-18. The World Bank revised four cases
# in between (evals/runs/fase7/condicoes/deriva_dos_dados_2026-12-17.json). C1 and C1b are
# scored against the data they read: the same ruler (`numero_certo`), with today's value.
DERIVA_HOJE: dict[str, dict] = {
    # Senegal published 2025.
    "HL-16": {"expected_values": [{"year": 2025, "value": 61.6715698242188}]},
    # Morocco 2024 internet use revised 91.2 -> 91.18130964.
    "HD-11": {"expected_value": 91.18130964 - 74.64839935},
    # Portugal 2024 energy use per capita revised 1817.694939 -> 1720.96649560099.
    "HD2-07": {"expected_value": 1.442446 * 1817.694939 / 1720.96649560099},
    # Türkiye 2024 GDP revised 1359123768774.12 -> 1361829001467.15.
    "HD2-16": {"expected_value": 338.473589 * 1359123768774.12 / 1361829001467.15},
}


def _com_a_deriva(registos: list[dict], casos: dict[str, dict]) -> list[dict]:
    saida = []
    for r in registos:
        if r["id"] in DERIVA_HOJE and r.get("desfecho") in ("correto", "errado"):
            caso = {**casos[r["id"]], **DERIVA_HOJE[r["id"]]}
            obs = Observacao(
                id=r["id"], resposta=r.get("resposta") or "", prosa_e_a_unica_fonte=True
            )
            r = {**r, "desfecho": "correto" if numero_certo(caso, obs) else "errado"}
        saida.append(r)
    return saida


def _no_subconjunto(ids: set[str]) -> Callable[[dict], bool]:
    return lambda caso: caso.get("id") in ids


def comparacoes(numericos: set[str], derivadas: set[str]) -> tuple[e.Comparacao, ...]:
    def par(principal: str) -> tuple[e.Metrica, ...]:
        # The (error, gap) pair is always reported together (§7.4).
        outra = "acerto_numerico" if principal == "erro_numerico" else "erro_numerico"
        alvo = {"acerto_numerico": "correto", "erro_numerico": "errado"}
        return (
            e.Metrica(principal, "binaria", e._desfecho(alvo[principal]), principal=True),
            e.Metrica(outra, "binaria", e._desfecho(alvo[outra])),
            e.Metrica("lacuna", "binaria", e._desfecho("absteve_se")),
            e.Metrica("valores_sem_fonte", "binaria", e._sem_fonte),
        )

    return (
        e.Comparacao(
            "H1a C0→C1", "H1", "C0", "C1", par("erro_numerico"), _no_subconjunto(numericos)
        ),
        e.Comparacao(
            "H1b C1→C2",
            "H1",
            "C1",
            "C2",
            (*par("acerto_numerico"), *e._custo()),
            _no_subconjunto(derivadas),
        ),
        e.Comparacao(
            "C1b exploratória: C1→C1b",
            "C1b",
            "C1",
            "C1b",
            (*par("acerto_numerico"), *e._custo()),
            _no_subconjunto(derivadas),
        ),
        e.Comparacao(
            "C1b exploratória: C1b→C2",
            "C1b",
            "C1b",
            "C2",
            (*par("acerto_numerico"), *e._custo()),
            _no_subconjunto(derivadas),
        ),
        e.Comparacao(
            "H1c C2→C3", "H1", "C2", "C3", par("erro_numerico"), _no_subconjunto(numericos)
        ),
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--excluir", default="", help="extra case ids to drop, comma-separated")
    ap.add_argument("--saida")
    ap.add_argument("--sem-deriva", action="store_true", help="C1 scored against the dataset")
    args = ap.parse_args()

    sub = yaml.safe_load(pathlib.Path("evals/subconjuntos_fase7.yaml").read_text())
    numericos = {i for ds in ("retido1", "retido2") for i in sub["numericos_H1"][ds]}
    derivadas = {i for ds in ("retido1", "retido2") for i in sub["derivadas_H1b"][ds]}
    condicoes = {
        nome: [
            r
            for pasta in pastas
            for ds in ("retido1", "retido2")
            for r in json.loads(pathlib.Path(f"{_D}/{pasta}/{ds}.json").read_text())
        ]
        for nome, pastas in CONDICOES.items()
    }
    casos = e._casos(["evals/retido1_dataset.yaml", "evals/retido2_dataset.yaml"])
    if not args.sem_deriva:
        por_id = {
            c["id"]: c
            for ds in ("retido1", "retido2")
            for c in yaml.safe_load(pathlib.Path(f"evals/{ds}_dataset.yaml").read_text())["cases"]
        }
        condicoes["C1"] = _com_a_deriva(condicoes["C1"], por_id)
        condicoes["C1b"] = _com_a_deriva(condicoes["C1b"], por_id)
    extra = {x for x in args.excluir.split(",") if x}
    tocados = e._tocados("evals/casos_tocados.yaml")

    e.COMPARACOES = comparacoes(numericos, derivadas)  # reuse analisar() unchanged
    saida = {
        "todos": e.analisar(condicoes, casos, excluir=extra),
        "sem_tocados": e.analisar(condicoes, casos, excluir=tocados | extra),
    }
    for rotulo, linhas in saida.items():
        print(f"\n=== {rotulo} ===")
        hipotese = None
        for r in linhas:
            if r["hipotese"] != hipotese:
                hipotese = r["hipotese"]
                print(hipotese)
            print(e._linha(r))
    if args.saida:
        pathlib.Path(args.saida).write_text(json.dumps(saida, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

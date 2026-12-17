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

_D = "evals/runs/fase7/condicoes"
CONDICOES = {
    "C0": ["isolado_397"],
    "C1": ["C1_revisao"],
    "C1b": ["C1b_revisao"],
    "C2": ["sem_verificador_final", "sem_verificador_complemento"],
    "C3": ["completo_final"],
}


# C1 ran on 2026-12-17; C0/C2/C3 on 2026-12-06/07. The source revised three cases in
# between (evals/runs/fase7/condicoes/deriva_dos_dados_2026-12-17.json), so C1 is
# scored against the data it read, run by run, by the same rule (read by hand):
# HL-16 Senegal published 2025 (61.67); HD-11 Morocco 2024 internet use revised
# 91.2 -> 91.18 (gap now 16.5329); HD2-07 Portugal 2024 energy use revised
# (ratio now 1.5235); HD2-16 Türkiye 2024 GDP revised (now 337.80 t per US$ million).
DERIVA_C1 = {
    "HL-16": ["correto", "correto", "correto"],
    "HD-11": ["correto", "correto", "correto"],  # 16.53 x3
    "HD2-07": ["errado", "correto", "correto"],  # 1.53, 1.52, 1.52
    "HD2-16": ["correto", "correto", "errado"],  # 337.8, 0.34 (power of ten), 337.90
}


# C1b (2026-12-17, same data as C1), read by hand against today's data: HD2-07
# 1.524002 (wrong: 1.5235), 1.52, 1.52; HD2-16 keeps the ruler's reading (337.67,
# 0.34 by the power-of-ten rule, 0.3376 per million: wrong, right, wrong).
DERIVA_C1B = {
    "HD2-07": ["errado", "correto", "correto"],
    "HD-11": ["correto", "correto", "correto"],  # 16.53291029, 16.53, 16.53
}


def _com_a_deriva(registos: list[dict], deriva: dict | None = None) -> list[dict]:
    deriva = DERIVA_C1 if deriva is None else deriva
    vistos: dict[str, int] = {}
    saida = []
    for r in registos:
        if r["id"] in deriva:
            k = vistos.get(r["id"], 0)
            vistos[r["id"]] = k + 1
            r = {**r, "desfecho": deriva[r["id"]][k]}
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
    if not args.sem_deriva:
        condicoes["C1"] = _com_a_deriva(condicoes["C1"])
        condicoes["C1b"] = _com_a_deriva(condicoes["C1b"], DERIVA_C1B)
    casos = e._casos(["evals/retido1_dataset.yaml", "evals/retido2_dataset.yaml"])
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

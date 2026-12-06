"""H1a separada por tipo de pergunta: análise secundária, fora do pré-registo.

Uma consulta não envolve cálculo, e nela a diferença entre o isolado e o
sem_verificador são só os dados; nas derivadas entra também o sandbox.
Decidida depois de ver os resultados (2026-12-03), por isso sem Holm.

    uv run --no-sync python -m evals.h1a_por_tipo
"""

import json
import pathlib

from evals import estatistica as e

CONDICOES = pathlib.Path("evals/runs/fase7/condicoes")
DATASETS = ["evals/retido1_dataset.yaml", "evals/retido2_dataset.yaml"]


def _ler(*pastas: str) -> list[dict]:
    return [
        r
        for pasta in pastas
        for f in sorted((CONDICOES / pasta).glob("*.json"))
        if not f.name.endswith(".meta.json")
        for r in json.loads(f.read_text())
    ]


def main() -> None:
    # A régua da ADR 397 nos dois braços em prosa: o isolado relido e a condição
    # (2) com os números escritos pelo modelo. As corridas antigas ficam como registo.
    isolado = _ler("isolado_397")
    sem_verificador = _ler("sem_verificador_397")
    casos = e._casos(DATASETS)
    tocados = e._tocados("evals/casos_tocados.yaml")
    ids = {r["id"] for r in isolado}
    metrica = e.Metrica("erro_numerico", "binaria", e._desfecho("errado"))
    base = e.valores_por_caso(isolado, casos, metrica)
    trat = e.valores_por_caso(sem_verificador, casos, metrica)
    for tipo in sorted({casos[i]["type"] for i in ids}):
        for rotulo, excluir in (("todos", set()), ("sem_tocados", tocados)):
            sel = {i for i in ids if casos[i]["type"] == tipo and i not in excluir}
            r = e.comparar(base, trat, metrica, sel)
            print(f"{tipo:17s} {rotulo:11s}", e._linha(r).strip())


if __name__ == "__main__":
    main()

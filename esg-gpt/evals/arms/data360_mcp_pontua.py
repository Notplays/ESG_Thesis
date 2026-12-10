"""Pontua as respostas do braço Data360 e do sem_sandbox com a régua da prosa (ADR 397).

PYTHONPATH=. uv run --no-sync python evals/arms/data360_mcp_pontua.py \\
        evals/runs/fase7/data360/h1b_d360_comb.json
"""

import collections
import json
import pathlib
import sys

import yaml

from evals.runner import Observacao, numero_certo

R = pathlib.Path("evals")
casos = {}
for ds in ("retido1", "retido2"):
    for c in yaml.safe_load((R / f"{ds}_dataset.yaml").read_text())["cases"]:
        casos[c["id"]] = c
ids = yaml.safe_load((R / "subconjuntos_fase7.yaml").read_text())["derivadas_H1b"]
ids = [i for v in ids.values() for i in v] if isinstance(ids, dict) else ids


def pontua(respostas):
    out = {}
    for i in ids:
        if i not in respostas:
            continue
        out[i] = numero_certo(
            casos[i], Observacao(id=i, resposta=respostas[i] or "", prosa_e_a_unica_fonte=True)
        )
    return out


ref = {}
for ds in ("retido1", "retido2"):
    for r in json.loads((R / f"runs/fase7/condicoes/sem_sandbox_final/{ds}.json").read_text()):
        ref[r["id"]] = r.get("resposta")
d360 = {r["id"]: r["resposta"] for r in json.loads(pathlib.Path(sys.argv[1]).read_text())}
a, b = pontua(ref), pontua(d360)


def op(i):
    return casos[i].get("unit")


tab = collections.defaultdict(lambda: [0, 0, 0, 0, 0])
for i in ids:
    if a.get(i) is None and b.get(i) is None:
        continue
    t = tab[op(i)]
    t[0] += 1
    t[1] += a.get(i) is True
    t[2] += b.get(i) is True
for i in ids:
    print(i, op(i), "sem_sandbox", a.get(i), "d360", b.get(i))
print("\npor operação: n, sem_sandbox, d360")
for k, v in tab.items():
    print(k, v[:3])
n = sum(v[0] for v in tab.values())
print(
    "total n",
    n,
    "sem_sandbox",
    sum(v[1] for v in tab.values()),
    "d360",
    sum(v[2] for v in tab.values()),
)

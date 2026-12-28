"""H1 and H3 statistics on the unseen test set (ADR 463/464). Same tests as `evals/estatistica.py`.

    uv run python -m evals.estatistica_teste --lista-escala  # accepted by scale only
    uv run python -m evals.estatistica_teste [--escala-errada C3:HD4-14,C2:HD4-14:1227]

`--escala-errada COND:CASE[:text]` marks as wrong the answers of CASE (containing `text`) whose
value matches only by a power of ten while the unit written is wrong.
"""

import argparse
import json
import pathlib

from evals import estatistica as e
from evals.estatistica_revisao import comparacoes
from evals.runner import Observacao, avaliar, caso_comparavel

D = pathlib.Path("evals/runs/teste")
DATASET = "evals/teste_dataset.yaml"


def le(nome: str) -> list[dict]:
    return json.loads((D / f"{nome}.json").read_text())


def notas_de_escala(r: dict, caso: dict) -> list[str]:
    obs = Observacao(id=r["id"], resposta=r.get("resposta") or "", prosa_e_a_unica_fonte=True)
    return [n for n in avaliar(caso_comparavel(caso), obs).notas if "mesma quantidade" in n]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lista-escala", action="store_true")
    ap.add_argument("--escala-errada", default="")
    ap.add_argument("--saida")
    ap.add_argument("--teste2", action="store_true", help="the second test, H1 only (ADR 467)")
    args = ap.parse_args()
    global D
    if args.teste2:
        D = D.with_name("teste2")
    casos = e._casos([DATASET.replace("teste_", "teste2_") if args.teste2 else DATASET])
    h1 = ("C0", "C1", "C2", "C3") if args.teste2 else ("C0", "C1", "C2", "C3", "producao")
    cond = {n: le(n) for n in h1 + (() if args.teste2 else ("R0", "R1", "R3", "forcada"))}

    if args.lista_escala:
        for n in h1:
            for r in cond[n]:
                if r.get("desfecho") == "correto" and (
                    notas := [*r["notas"], *notas_de_escala(r, casos[r["id"]])]
                ):
                    print(n, r["id"], casos[r["id"]].get("unit"), notas, "|", r["resposta"][:350])
        return

    for regra in filter(None, args.escala_errada.split(",")):
        nome, cid, *texto = regra.split(":")
        for r in cond[nome]:
            if r["id"] == cid and all(t in r["resposta"].replace(",", "") for t in texto):
                r["desfecho"] = "errado"

    num = {i for i, c in casos.items() if c["type"] in ("lookup", "derived_analysis")}
    der = {i for i, c in casos.items() if c["type"] == "derived_analysis"}
    for n in h1:
        for rotulo, ids in (("lookup", num - der), ("derived", der)):
            rs = [r for r in cond[n] if r["id"] in ids]
            conta = {
                d: sum(r["desfecho"] == d for r in rs) for d in ("correto", "errado", "absteve_se")
            }
            print(n, rotulo, len(rs), conta)

    e_h3 = tuple(c for c in e.COMPARACOES if c.familia == "H3")
    e.COMPARACOES = tuple(c for c in comparacoes(num, der) if c.familia == "H1")
    linhas = e.analisar(cond, casos)
    if not args.teste2:
        linhas += _h3(cond, casos, e_h3)
    anterior = None
    for r in linhas:
        if r["hipotese"] != anterior:
            anterior = r["hipotese"]
            print(anterior)
        print(e._linha(r))
    if args.saida:
        pathlib.Path(args.saida).write_text(json.dumps(linhas, indent=2, ensure_ascii=False))


def _h3(cond: dict, casos: dict, comparacoes_h3: tuple) -> list[dict]:
    e.COMPARACOES = comparacoes_h3
    corridas = {"C0": cond["R0"], "C1": cond["R1"], "C2": cond["C3"], "C3": cond["R3"]}
    rec = {f"C{i}": le(f"recuperacao_R{i}") for i in range(4)}
    h3 = e.analisar(corridas, casos, recuperacao=rec)
    for r in h3:
        r["hipotese"] = r["hipotese"].replace("C", "R")
    return h3


if __name__ == "__main__":
    main()

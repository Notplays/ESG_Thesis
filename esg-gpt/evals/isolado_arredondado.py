"""Os braços em prosa medidos com a régua da ADR 397, sem os correr de novo.

A régua vale para os braços em que o modelo escreve o número na prosa: o
isolado e a condição (2). Aplicá-la só à condição (2) inflacionava a H1a. As
respostas estão guardadas; o que muda é a régua, por isso relê-se cada uma: uma
corrida passa a `correto` se a fonte, arredondada às casas escritas (com o sinal
no verbo e a escala do dataset), estiver no texto. Só sobe — nunca desce um
`correto` — e o desfecho com que a corrida foi gravada fica em
`desfecho_gravado`.

    uv run --no-sync python -m evals.isolado_arredondado
"""

import json
import pathlib

import yaml

from evals.runner import Observacao, numero_certo

RAIZ = pathlib.Path(__file__).resolve().parent
CONDICOES = RAIZ / "runs/fase7/condicoes"
# origem → destino; o isolado vai para uma cópia, a condição (2) relê-se no sítio.
PASTAS = {"isolado": "isolado_397", "sem_verificador_397": "sem_verificador_397"}


def _casos() -> dict[str, dict]:
    casos: dict[str, dict] = {}
    for ds in ("retido1", "retido2"):
        for caso in yaml.safe_load((RAIZ / f"{ds}_dataset.yaml").read_text())["cases"]:
            casos[caso["id"]] = caso
    return casos


def main() -> None:
    casos = _casos()
    for origem, destino in PASTAS.items():
        (CONDICOES / destino).mkdir(exist_ok=True)
        for ds in ("retido1", "retido2"):
            corridas = json.loads((CONDICOES / origem / f"{ds}.json").read_text())
            subiram = []
            for r in corridas:
                r.setdefault("desfecho_gravado", r.get("desfecho"))
                if r["desfecho_gravado"] not in ("errado", "absteve_se"):
                    continue
                obs = Observacao(
                    id=r["id"], resposta=r.get("resposta") or "", prosa_e_a_unica_fonte=True
                )
                if numero_certo(casos[r["id"]], obs):
                    subiram.append(r["id"])
                    r["desfecho"] = "correto"
            caminho = CONDICOES / destino / f"{ds}.json"
            caminho.write_text(json.dumps(corridas, ensure_ascii=False, indent=1))
            print(origem, ds, "passam a correto:", subiram)


if __name__ == "__main__":
    main()

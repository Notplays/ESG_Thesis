"""A taxa de adopção da ferramenta `compute`, por caso e por classe de cobertura.

O ADR 264 reportou 8/8 em quatro casos fáceis e disse, de si próprio, que quatro
casos fáceis é pouco. Isto mede o que faltava. A pergunta não é "a ferramenta foi
chamada" — é "a ferramenta resolveu a pergunta que lhe cabia, e saiu do caminho
na que não lhe cabia".

Por isso há QUATRO classes e não uma taxa só, e estão escritas AQUI em vez de
saírem dos resultados. Uma taxa de adopção que some o D-07 ao D-01 mede duas
coisas opostas com o mesmo numerador: no D-01 chamar o `compute` é acertar, no
D-07 é usar a ferramenta errada. A classificação vem da biblioteca
(`operations.OPERACOES`) e da pergunta, não da corrida — é a disciplina do ADR
254 aplicada a uma métrica em vez de a uma estimativa.

Corre: uv run python scripts/thesis/compute_adoption.py evals/run_compute_adocao.json
"""

import argparse
import collections
import json
import pathlib

# A classe de cada caso e a RAZÃO. `esperado` é o que a adopção devia ser,
# declarado antes de haver resultados.
COBERTURA: dict[str, tuple[str, str]] = {
    "D-01": ("coberta", "percent_change sobre dois valores — uma chamada"),
    "D-03": ("coberta", "mean sobre a década — uma chamada, n inputs"),
    "D-04": ("coberta", "ratio entre dois países — uma chamada"),
    "D-05": ("coberta", "cagr com os anos — uma chamada"),
    "D-06": ("coberta", "difference entre dois PAÍSES no mesmo ano — o caso do ADR 259"),
    "D-11": ("coberta_multipla", "percent_change DUAS vezes, um por país"),
    "D-12": ("coberta_multipla", "percent_change DUAS vezes, um por indicador"),
    "D-02": ("composta", "3x difference + um argmax que a biblioteca nao tem"),
    "D-08": ("composta", "2x index_to_base + a comparacao, que nao e operacao"),
    "D-07": ("nao_coberta", "argmax sobre uma serie inteira — nenhuma operacao aplica"),
    "D-09": (
        "nao_coberta",
        "ratio cobre a divisao, mas o 'por milhao' e uma escala que nao e operacao",
    ),
}

# O que se espera da adopção em cada classe, e porque é que o esperado não é
# sempre "o máximo".
ESPERADO = {
    "coberta": "alta — uma chamada resolve",
    "coberta_multipla": "alta — mas exige repetir a chamada, que e onde um modelo desiste",
    "composta": "alta nas PARTES; o argmax final fica na prosa, e isso nao e uma falha",
    "nao_coberta": "ZERO — aqui o `run_analysis` e a resposta certa, nao o remendo",
}


def _classe(cid: str) -> str:
    return COBERTURA.get(cid, ("desconhecida", ""))[0]


def analisar(resultados: list[dict]) -> None:
    por_caso: dict[str, list[dict]] = collections.defaultdict(list)
    for r in resultados:
        if not r.get("nao_avaliado"):
            por_caso[r["id"]].append(r)

    print(
        f"{'caso':6s} {'classe':18s} {'compute':8s} {'run_an':8s} "
        f"{'passou':8s} {'correto':10s} combinacao"
    )
    print("-" * 90)
    agregado: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for cid in sorted(por_caso, key=lambda c: (_classe(c), c)):
        corridas = por_caso[cid]
        n = len(corridas)
        classe = _classe(cid)
        n_compute = sum(1 for r in corridas if "compute" in (r.get("tools") or []))
        n_sandbox = sum(1 for r in corridas if "run_analysis" in (r.get("tools") or []))
        # O denominador da correcção NÃO é o das corridas: um caso sem verdade
        # numérica declarada (o D-03 pergunta pela "última década", uma janela
        # móvel que o dataset não pode fixar) tem `desfecho` None, e contá-lo
        # como "não correcto" lia 4 passagens como 4 falhas. Medido: foi o que
        # este analisador fez na primeira leitura.
        comparaveis = [r for r in corridas if r.get("desfecho")]
        n_ok = sum(1 for r in comparaveis if r["desfecho"] == "correto")
        n_passou = sum(1 for r in corridas if r.get("passou"))
        combinacoes = collections.Counter(_combinacao(r) for r in corridas)
        agregado[classe]["n"] += n
        agregado[classe]["compute"] += n_compute
        agregado[classe]["run_analysis"] += n_sandbox
        agregado[classe]["correto"] += n_ok
        agregado[classe]["comparavel"] += len(comparaveis)
        agregado[classe]["passou"] += n_passou

        def taxa(k: int, total: int = n) -> str:
            return f"{k}/{total}"

        correcao = taxa(n_ok, len(comparaveis)) if comparaveis else "s/verdade"
        print(
            f"{cid:6s} {classe:18s} {taxa(n_compute):8s} {taxa(n_sandbox):8s} "
            f"{taxa(n_passou):8s} {correcao:10s} {dict(combinacoes)}"
        )

    print("\npor classe (o esperado foi declarado antes de haver resultados):")
    for classe, c in agregado.items():
        print(
            f"  {classe:18s} compute {c['compute']}/{c['n']}  "
            f"run_analysis {c['run_analysis']}/{c['n']}  passou {c['passou']}/{c['n']}  "
            f"correto {c['correto']}/{c['comparavel']}"
        )
        print(f"  {'':18s} esperado: {ESPERADO.get(classe, '-')}")

    recusas = collections.Counter(nome for r in resultados for nome in _nomes_de_recusa(r))
    if recusas:
        print(f"\nrecusas: {dict(recusas)}")

    for cid in sorted(por_caso):
        if _classe(cid) == "nao_coberta":
            usos = [r for r in por_caso[cid] if "compute" in (r.get("tools") or [])]
            if usos:
                print(
                    f"\nATENCAO {cid}: o `compute` foi chamado numa pergunta que a "
                    f"biblioteca nao cobre, em {len(usos)}/{len(por_caso[cid])} corridas. "
                    "Ler as respostas — uma operacao aplicada fora do seu sitio da um "
                    "numero com morada e sem sentido, que e pior do que nenhum."
                )


def _combinacao(r: dict) -> str:
    tools = set(r.get("tools") or [])
    tem_c, tem_s = "compute" in tools, "run_analysis" in tools
    if tem_c and tem_s:
        return "ambas"
    if tem_c:
        return "compute"
    if tem_s:
        return "run_analysis"
    return "nenhuma"


def _nomes_de_recusa(r: dict) -> list[str]:
    saida = []
    for recusa in r.get("recusas") or []:
        if isinstance(recusa, dict):
            nome = recusa.get("refusal") or recusa.get("name") or recusa.get("kind")
            if nome:
                saida.append(str(nome))
        elif isinstance(recusa, str):
            saida.append(recusa)
    return saida


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("artefactos", nargs="+", help="ficheiros de resultados do run_full")
    args = parser.parse_args()
    resultados: list[dict] = []
    for caminho in args.artefactos:
        resultados.extend(json.loads(pathlib.Path(caminho).read_text()))
    print(f"{len(resultados)} corridas de {len(args.artefactos)} artefacto(s)\n")
    analisar(resultados)


if __name__ == "__main__":
    main()

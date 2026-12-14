"""Compara dois braços de uma hipótese, emparelhado por CASO.

Escrito ANTES de os números chegarem, de propósito: escolher o teste depois de
ver os dados é escolher o teste que dá o resultado que se quer. As decisões
abaixo são todas defensáveis sem saber o resultado, e é isso que as torna
reportáveis.

POR QUE NÃO UM McNEMAR DE CORRIDA ÚNICA. Esta tese já mediu que 15 de 80 casos
trocam de lado entre duas corridas de código idêntico (ADR 182/254). Uma corrida
por braço transforma essa oscilação em discordância — nos DOIS sentidos — e é
exactamente isso que destrói o poder de um teste emparelhado: os pares
discordantes gastam-se em ruído em vez de medirem o efeito.

O QUE SE FAZ EM VEZ DISSO. Cada caso contribui uma TAXA em [0,1] sobre n
repetições, não um bit. Dois testes, reportados juntos:

  - Wilcoxon de postos sinalizados sobre as taxas por caso. Usa a magnitude da
    diferença (8/8 contra 2/8 pesa mais do que 5/8 contra 4/8), que é informação
    que um McNemar deita fora.
  - McNemar exacto sobre a MAIORIA por caso, como ponte para a §7.3, que o
    promete. Reportado com o número de pares discordantes à vista, porque é
    desse número que o poder depende — e não do número de casos.

E um bootstrap IC95% da diferença média de taxas, que é o tamanho do efeito.
Reportar um p sem ele responde "é diferente?" e cala "quanto?".

Corre: uv run python -m scripts.thesis.compare_arms A.json B.json [--nome-a X --nome-b Y]
"""

import argparse
import json
import pathlib
import random
import statistics
from math import comb

import yaml

from evals.run_full import erros_relativos
from evals.runner import Observacao


def _taxas(caminho: pathlib.Path) -> dict[str, list[bool]]:
    """Por caso, o desfecho de cada repetição como acerto/não-acerto.

    Só os casos com desfecho: um caso sem verdade declarada, um 429 ou uma falha
    da fonte não são respostas àquela pergunta e não entram no denominador
    (ADR 182)."""
    por_caso: dict[str, list[bool]] = {}
    for linha in json.loads(caminho.read_text()):
        if not linha.get("desfecho"):
            continue
        por_caso.setdefault(linha["id"], []).append(linha["desfecho"] == "correto")
    return por_caso


def _custo(caminho: pathlib.Path) -> dict[str, list[tuple[float, int]]]:
    """Por caso, (latência, tokens) de cada repetição medida.

    A §7.2 reporta o custo AO LADO de cada número de qualidade, e a pergunta da
    H2a é inteiramente sobre custo. Uma condição que acerta mais e custa o dobro
    é uma decisão de arquitectura, não uma vitória — e sem estas duas colunas
    não há decisão nenhuma para tomar."""
    por_caso: dict[str, list[tuple[float, int]]] = {}
    for linha in json.loads(caminho.read_text()):
        if linha.get("nao_avaliado") or linha.get("erro"):
            # Um 429 inflaciona a latência e não é uma resposta do sistema.
            continue
        tokens = sum((linha.get("tokens") or {}).values())
        por_caso.setdefault(linha["id"], []).append((linha.get("latencia_s") or 0.0, tokens))
    return por_caso


def _percentil(ordenados: list[float], p: float) -> float:
    if not ordenados:
        return 0.0
    return ordenados[min(len(ordenados) - 1, int(round(p / 100 * (len(ordenados) - 1))))]


def _erros(caminho: pathlib.Path, casos: dict[str, dict]) -> dict[str, list[float]]:
    """Por caso, o erro relativo de cada repetição medida.

    POR QUANTO falha, e não só SE falha. Sem isto, "0 de 8" descreve
    igualmente um caso que erra 0.01% e um que erra 100% — e são capacidades
    diferentes do modelo, não graus da mesma. Medido: o D-04 calcula o rácio
    certo a quatro casas decimais e a correspondência exacta exige sete,
    enquanto o D-09 erra a escala por um factor de 870 mil. Reportar os dois
    como "falhou" é perder o achado.

    RECALCULADO dos valores citados, e não lido do campo `erros_relativos` da
    corrida: é para isto que o arnês guarda os VALORES e não só os nomes dos
    campos. Mudar a forma de medir obrigaria, de outro modo, a pagar outra
    corrida só para reavaliar o que já se mediu — e foi exactamente o que
    aconteceu aqui, quando a tolerância de unidade entrou no cálculo depois de
    as corridas estarem feitas.
    """
    por_caso: dict[str, list[float]] = {}
    for linha in json.loads(caminho.read_text()):
        if linha.get("nao_avaliado") or linha.get("erro"):
            continue
        caso = casos.get(linha["id"])
        if caso is None:
            continue
        obs = Observacao(id=linha["id"], valores_citados=list(linha.get("valores_citados") or []))
        por_caso.setdefault(linha["id"], []).extend(erros_relativos(caso, obs))
    return por_caso


# As faixas separam o que a passagem/falha funde. O corte em 0.1% não é um
# limiar de aceitação — é onde o arredondamento de quatro casas decimais cai, e
# serve para o LER, não para o aprovar: a exatidão exacta continua a ser a
# métrica (§7.2).
_FAIXAS = ((0.001, "<0.1%"), (0.01, "0.1-1%"), (0.1, "1-10%"), (float("inf"), ">10%"))


def _faixa(erro: float) -> str:
    for limite, nome in _FAIXAS:
        if erro < limite:
            return nome
    return ">10%"


def _mcnemar_exacto(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2**n)


def _wilcoxon(diferencas: list[float]) -> tuple[float, int]:
    """Estatística W e o n efectivo. Exacto por enumeração quando n<=20, que é o
    caso aqui — as derivadas são oito. Nada de aproximação normal com n=8, que
    é onde ela falha."""
    nao_nulas = [d for d in diferencas if d != 0]
    n = len(nao_nulas)
    if n == 0:
        return 1.0, 0
    ordenadas = sorted(nao_nulas, key=abs)
    postos: list[float] = []
    i = 0
    while i < len(ordenadas):
        j = i
        while j + 1 < len(ordenadas) and abs(ordenadas[j + 1]) == abs(ordenadas[i]):
            j += 1
        medio = (i + j) / 2 + 1  # postos médios para empates
        postos += [medio] * (j - i + 1)
        i = j + 1
    w_mais = sum(p for p, d in zip(postos, ordenadas, strict=True) if d > 0)
    w_menos = sum(p for p, d in zip(postos, ordenadas, strict=True) if d < 0)
    observado = min(w_mais, w_menos)
    # Distribuição exacta: cada sinal é +/- com igual probabilidade sob a nula.
    contagem = 0
    total = 2**n
    for mascara in range(total):
        soma = sum(p for k, p in enumerate(postos) if mascara >> k & 1)
        if min(soma, sum(postos) - soma) <= observado:
            contagem += 1
    return contagem / total, n


def _bootstrap(diferencas: list[float], repeticoes: int = 10000) -> tuple[float, float]:
    """IC95% da diferença MÉDIA de taxas, por reamostragem dos CASOS.

    Reamostram-se os casos e não as corridas: é o caso a unidade independente, e
    reamostrar corridas do mesmo caso trataria oito medições da mesma pergunta
    como oito perguntas — um intervalo falsamente estreito."""
    aleatorio = random.Random(20261104)  # noqa: S311 — reamostragem, não cripto
    medias = []
    n = len(diferencas)
    for _ in range(repeticoes):
        amostra = [diferencas[aleatorio.randrange(n)] for _ in range(n)]
        medias.append(statistics.fmean(amostra))
    medias.sort()
    return medias[int(0.025 * repeticoes)], medias[int(0.975 * repeticoes) - 1]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("a")
    parser.add_argument("b")
    parser.add_argument("--nome-a", default="A")
    parser.add_argument("--nome-b", default="B")
    parser.add_argument("--dataset", default="evals/golden_dataset.yaml")
    args = parser.parse_args()

    taxas_a = _taxas(pathlib.Path(args.a))
    taxas_b = _taxas(pathlib.Path(args.b))
    comuns = sorted(set(taxas_a) & set(taxas_b))
    if not comuns:
        raise SystemExit("nenhum caso em comum: os dois braços não correram o mesmo conjunto")
    so_a, so_b = sorted(set(taxas_a) - set(comuns)), sorted(set(taxas_b) - set(comuns))
    if so_a or so_b:
        # DITO e não silenciado: um caso medido num braço e não no outro não se
        # empareilha, e desaparecer com ele em silêncio muda o conjunto sem
        # ninguém saber.
        print(f"fora do emparelhamento — só em {args.nome_a}: {so_a} · só em {args.nome_b}: {so_b}")

    print(f"\n{'caso':8s} {args.nome_a:>12s} {args.nome_b:>12s}   diferença")
    diferencas, b_disc, c_disc = [], 0, 0
    for cid in comuns:
        ra, rb = statistics.fmean(taxas_a[cid]), statistics.fmean(taxas_b[cid])
        diferencas.append(ra - rb)
        na, nb = len(taxas_a[cid]), len(taxas_b[cid])
        marca = "" if ra == rb else ("  <-" if ra > rb else "  ->")
        print(
            f"{cid:8s} {sum(taxas_a[cid])}/{na:<10d} {sum(taxas_b[cid])}/{nb:<10d} "
            f"{ra - rb:+.3f}{marca}"
        )
        # Maioria por caso, para a ponte com o McNemar da §7.3. Um empate (4/8
        # contra 4/8) não é discordância em sentido nenhum.
        if (ra > 0.5) != (rb > 0.5):
            if ra > rb:
                b_disc += 1
            else:
                c_disc += 1

    media = statistics.fmean(diferencas)
    print(f"\n{len(comuns)} casos emparelhados")
    print(f"diferença média de taxas ({args.nome_a} - {args.nome_b}): {media:+.3f}")
    baixo, alto = _bootstrap(diferencas)
    print(f"bootstrap IC95%: [{baixo:+.3f}, {alto:+.3f}]")
    p_w, n_w = _wilcoxon(diferencas)
    print(f"Wilcoxon exacto sobre as taxas: p={p_w:.4f}  (n efectivo={n_w}, empates excluídos)")
    print(
        f"McNemar exacto sobre a maioria: p={_mcnemar_exacto(b_disc, c_disc):.4f}  "
        f"(pares discordantes b={b_disc} c={c_disc})"
    )
    # --- custo, emparelhado pelos mesmos casos ----------------------------
    custo_a, custo_b = _custo(pathlib.Path(args.a)), _custo(pathlib.Path(args.b))
    print()
    for nome, dados in ((args.nome_a, custo_a), (args.nome_b, custo_b)):
        medicoes = [m for cid in comuns for m in dados.get(cid, [])]
        if not medicoes:
            continue
        latencias = sorted(m[0] for m in medicoes)
        tokens = sorted(m[1] for m in medicoes)
        print(
            f"{nome:>12s}  latência p50 {_percentil(latencias, 50):6.1f}s "
            f"p95 {_percentil(latencias, 95):6.1f}s   "
            f"tokens p50 {_percentil(tokens, 50):7.0f} p95 {_percentil(tokens, 95):7.0f}"
        )
    # A diferença emparelhada POR CASO, que é o que um intervalo pode cobrir: a
    # latência varia mais entre perguntas do que entre condições, e comparar
    # medianas globais deixaria essa variação dentro do efeito.
    for etiqueta, indice, unidade in (("latência", 0, "s"), ("tokens", 1, "")):
        dif = [
            statistics.fmean(m[indice] for m in custo_a[cid])
            - statistics.fmean(m[indice] for m in custo_b[cid])
            for cid in comuns
            if custo_a.get(cid) and custo_b.get(cid)
        ]
        if not dif:
            continue
        baixo_c, alto_c = _bootstrap(dif)
        print(
            f"  {etiqueta}: diferença média por caso {statistics.fmean(dif):+.1f}{unidade} "
            f"IC95% [{baixo_c:+.1f}, {alto_c:+.1f}]"
        )

    # --- POR QUANTO falha, e não só se falha -------------------------------
    casos = {c["id"]: c for c in yaml.safe_load(pathlib.Path(args.dataset).read_text())["cases"]}
    erros_a = _erros(pathlib.Path(args.a), casos)
    erros_b = _erros(pathlib.Path(args.b), casos)
    if any(erros_a.values()) or any(erros_b.values()):
        print("\nerro relativo mediano por caso (n = repetições com número declarado)")
        for cid in comuns:
            ea, eb = erros_a.get(cid) or [], erros_b.get(cid) or []
            ma = f"{statistics.median(ea):7.2%} (n={len(ea)})" if ea else "       — "
            mb = f"{statistics.median(eb):7.2%} (n={len(eb)})" if eb else "       — "
            print(f"  {cid:8s} {args.nome_a}: {ma}   {args.nome_b}: {mb}")
        for nome, dados in ((args.nome_a, erros_a), (args.nome_b, erros_b)):
            todos = [e for cid in comuns for e in (dados.get(cid) or [])]
            if not todos:
                continue
            contagem = {n: 0 for _, n in _FAIXAS}
            for e in todos:
                contagem[_faixa(e)] += 1
            reparticao = " · ".join(f"{n} {contagem[n]}" for _, n in _FAIXAS)
            print(f"  {nome:>12s} n={len(todos)}: {reparticao}")
        print(
            "  (a faixa <0.1% é onde cai o arredondamento a quatro casas: uma falha de\n"
            "   exatidão exacta que NÃO é uma falha de cálculo — ler, não aprovar)"
        )

    if b_disc + c_disc < 6:
        # O poder de um teste emparelhado vem dos pares DISCORDANTES, não do
        # número de casos. Com menos de seis, nem a assimetria total atinge 5%.
        print(
            "\nAVISO: menos de 6 pares discordantes. Nem com assimetria total o McNemar "
            "chega a p<0.05 — o que se pode reportar é o intervalo, não um teste."
        )


if __name__ == "__main__":
    main()

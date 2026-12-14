"""As hipóteses da tese, comparação a comparação (§7.1, §7.3; ADR 382).

Lê os artefactos do `run_full` de cada condição e, para cada hipótese, testa
TODAS as métricas que ela declara. A tabela `COMPARACOES` é a especificação: o
que cada hipótese compara, em que casos, com que métrica e com que teste, e qual
é a métrica PRINCIPAL. Fixada antes de correr as condições, para a escolha da
principal não poder vir do resultado.

Regras, todas declaradas na tese:

- A UNIDADE é o caso. Com repetições, um caso binário resume-se por MAIORIA
  (passa em mais de metade das corridas); um contínuo pela MÉDIA. As corridas
  do mesmo caso estão correlacionadas, e tratá-las como independentes
  estreitaria os intervalos.
- Binárias: McNemar EXATO (binomial nos pares discordantes) + IC95% bootstrap
  da diferença de taxas. Contínuas: IC95% bootstrap da diferença (média ou
  percentil), reamostrando CASOS (n = 10 000, semente fixa).
- Holm por FAMÍLIA (H1, H2, H3), só sobre as métricas principais. As restantes
  levam IC sem correção e são exploratórias.
- Cada comparação corre com todos os casos e SEM os casos tocados (ADR 370).
- Um caso sem valor numa das condições (429, fonte em baixo, métrica que não se
  aplica) sai dessa comparação — não se imputa nada.

Corre:
    uv run python -m evals.estatistica \\
        --cond isolado=evals/runs/isolado.json \\
        --cond completo=evals/runs/completo.json ... \\
        [--datasets evals/retido1_dataset.yaml,evals/retido2_dataset.yaml] \\
        [--saida evals/runs/estatistica.json]

Uma comparação cujas condições não foram dadas é saltada, com aviso.
"""

import argparse
import json
import math
import pathlib
import random
import statistics
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import yaml

from evals import metricas_recuperacao

N_BOOTSTRAP = 10_000
SEMENTE = 20261201
ALFA = 0.05

# --------------------------------------------------------------------------
# Testes — puros, verificados à mão em tests/unit/test_estatistica.py
# --------------------------------------------------------------------------


def mcnemar_exato(b: int, c: int) -> float:
    """p bilateral do McNemar exato: binomial(b + c, 0,5) nos discordantes.

    b = casos em que só o tratamento acerta; c = só a base. Sem discordantes
    não há evidência nenhuma, e p = 1."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    cauda = sum(math.comb(n, i) for i in range(k + 1)) / 2**n
    return min(1.0, 2 * cauda)


def holm(pvalores: Sequence[float]) -> list[float]:
    """p ajustados de Holm-Bonferroni, na ordem de entrada."""
    m = len(pvalores)
    ordem = sorted(range(m), key=lambda i: pvalores[i])
    ajustados = [0.0] * m
    maximo = 0.0
    for posicao, i in enumerate(ordem):
        maximo = max(maximo, min(1.0, (m - posicao) * pvalores[i]))
        ajustados[i] = maximo
    return ajustados


def _estatistica(valores: Sequence[float], qual: str) -> float:
    if qual == "media":
        return statistics.fmean(valores)
    q = {"p50": 0.5, "p95": 0.95}[qual]
    ordenados = sorted(valores)
    # Interpolação linear entre ordens, a definição "7" do Hyndman & Fan.
    pos = q * (len(ordenados) - 1)
    baixo = math.floor(pos)
    alto = min(baixo + 1, len(ordenados) - 1)
    return ordenados[baixo] + (pos - baixo) * (ordenados[alto] - ordenados[baixo])


def bootstrap_diferenca(
    pares: Sequence[tuple[float, float]],
    qual: str = "media",
    n: int = N_BOOTSTRAP,
    semente: int = SEMENTE,
) -> tuple[float, float, float]:
    """(diferença observada, IC95% inferior, superior) de tratamento − base.

    Reamostra PARES (casos), e calcula a estatística em cada braço da amostra:
    para a média é a média das diferenças; para um percentil é a diferença dos
    percentis, que não é o percentil das diferenças."""
    if not pares:
        raise ValueError("sem pares")
    base = [b for b, _ in pares]
    trat = [t for _, t in pares]
    observada = _estatistica(trat, qual) - _estatistica(base, qual)
    gerador = random.Random(semente)  # noqa: S311 — reamostragem, não criptografia
    k = len(pares)
    diffs = []
    for _ in range(n):
        idx = [gerador.randrange(k) for _ in range(k)]
        diffs.append(
            _estatistica([trat[i] for i in idx], qual) - _estatistica([base[i] for i in idx], qual)
        )
    diffs.sort()
    # IC percentil: os quantis 2,5 % e 97,5 % das diferenças reamostradas.
    return observada, diffs[int(0.025 * n)], diffs[min(n - 1, math.ceil(0.975 * n) - 1)]


def por_caso(corridas: Sequence[float | None], tipo: str) -> float | None:
    """O valor de UM caso a partir das suas repetições.

    Binária: 1 se passa em MAIS de metade das corridas medidas (empate → 0,
    a hipótese não ganha com o desempate). Contínua: a média."""
    medidas = [v for v in corridas if v is not None]
    if not medidas:
        return None
    if tipo == "binaria":
        return 1.0 if sum(medidas) > len(medidas) / 2 else 0.0
    return statistics.fmean(medidas)


# --------------------------------------------------------------------------
# Métricas — cada uma lê UM registo do `run_full` (e o caso do dataset)
# --------------------------------------------------------------------------

Extrator = Callable[[dict, dict], float | None]


def _desfecho(alvo: str) -> Extrator:
    def f(r: dict, _caso: dict) -> float | None:
        d = r.get("desfecho")
        return None if d is None else float(d == alvo)

    return f


def _sem_fonte(r: dict, _caso: dict) -> float | None:
    v = r.get("valores_sem_fonte")
    return None if v is None else float(bool(v))


def _passou(r: dict, _caso: dict) -> float | None:
    return float(bool(r.get("passou")))


def _latencia(r: dict, _caso: dict) -> float | None:
    return r.get("latencia_s")


def _tokens(r: dict, _caso: dict) -> float | None:
    t = r.get("tokens")
    return None if t is None else float(sum(t.values()))


def _idas(r: dict, _caso: dict) -> float | None:
    return r.get("idas_ao_modelo")


def _frase_sinalizada(r: dict, _caso: dict) -> float | None:
    sinal = set(r.get("frases_sinalizadas") or {}) - {"declared_unverified"}
    return float(bool(sinal))


def _juiz_interveio(r: dict, _caso: dict) -> float | None:
    """ADR 379: o juiz no caminho teve de reescrever ou retirar alguma frase.
    Sem verificação por frase (não houve excertos) a métrica não se aplica."""
    turnos = r.get("verificacao_frases") or []
    if not turnos:
        return None
    return float(any((t.get("reescritas") or 0) + (t.get("retiradas") or 0) for t in turnos))


def _fidelidade(r: dict, _caso: dict) -> float | None:
    """ADR 380: afirmações sustentadas sobre afirmações, antes do corte."""
    turnos = r.get("verificacao_frases") or []
    afirmacoes = sum(t.get("afirmacoes") or 0 for t in turnos)
    if not afirmacoes:
        return None
    return sum(t.get("afirmacoes_sustentadas") or 0 for t in turnos) / afirmacoes


def _pergunta_de_recuperacao(r: dict, _caso: dict) -> tuple[list[int], int] | None:
    """(posições 1-based do ouro no top-10, total de ouro), do registo do
    `scripts/thesis/measure_h3.py` (ADR 383). O `run_full` não serve para isto: só vê
    os 3 a 5 excertos que chegam ao modelo, e o Recall@10 precisa do top-10."""
    if "posicoes_ouro" not in r or not r.get("total_ouro"):
        return None
    return list(r["posicoes_ouro"]), int(r["total_ouro"])


def _recuperacao(funcao: Callable[[list], float]) -> Extrator:
    def f(r: dict, caso: dict) -> float | None:
        p = _pergunta_de_recuperacao(r, caso)
        return None if p is None else funcao([p])

    return f


def _tipo_em(*tipos: str) -> Callable[[dict], bool]:
    return lambda caso: caso.get("type") in tipos


@dataclass(frozen=True)
class Metrica:
    nome: str
    tipo: str  # "binaria" | "continua"
    extrair: Extrator
    principal: bool = False
    estatistica: str = "media"  # "media" | "p50" | "p95"
    casos: Callable[[dict], bool] | None = None  # subconjunto; None = todos
    # "corrida": artefacto do `run_full`; "recuperacao": do `measure_h3`.
    fonte: str = "corrida"


@dataclass(frozen=True)
class Comparacao:
    hipotese: str
    familia: str
    base: str
    tratamento: str
    metricas: tuple[Metrica, ...]
    casos: Callable[[dict], bool] | None = None


def _custo(casos: Callable[[dict], bool] | None = None) -> tuple[Metrica, ...]:
    return (
        Metrica("latencia_p50_s", "continua", _latencia, estatistica="p50", casos=casos),
        Metrica("latencia_p95_s", "continua", _latencia, estatistica="p95", casos=casos),
        Metrica("tokens", "continua", _tokens, casos=casos),
        Metrica("idas_ao_modelo", "continua", _idas, casos=casos),
    )


_FACTUAIS = _tipo_em("lookup", "metadata")
_INTERPRETATIVAS = _tipo_em("interpretive", "mixed")

# A especificação. A ORDEM das métricas é a da tabela da tese; a principal é a
# primeira de cada hipótese (decisão do David, 2026-12-01).
COMPARACOES: tuple[Comparacao, ...] = (
    Comparacao(
        "H1",
        "H1",
        "isolado",
        "completo",
        (
            Metrica("acerto_numerico", "binaria", _desfecho("correto"), principal=True),
            Metrica("valores_sem_fonte", "binaria", _sem_fonte),
            Metrica("passa_asserções", "binaria", _passou),
            *_custo(),
        ),
    ),
    Comparacao(
        "H1a",
        "H1",
        "isolado",
        "sem_verificador",
        (
            Metrica("erro_numerico", "binaria", _desfecho("errado"), principal=True),
            Metrica("lacuna", "binaria", _desfecho("absteve_se")),
            Metrica("valores_sem_fonte", "binaria", _sem_fonte),
        ),
    ),
    Comparacao(
        "H1b",
        "H1",
        "sem_sandbox",
        "completo",
        (
            Metrica("acerto_numerico", "binaria", _desfecho("correto"), principal=True),
            Metrica("frase_sinalizada", "binaria", _frase_sinalizada),
            Metrica("tokens", "continua", _tokens),
            Metrica("latencia_p50_s", "continua", _latencia, estatistica="p50"),
        ),
        casos=_tipo_em("derived_analysis"),
    ),
    Comparacao(
        "H1c",
        "H1",
        "sem_verificador",
        "completo",
        (
            # O par (erro, lacuna) reporta-se SEMPRE junto (§7.4).
            Metrica("erro_numerico", "binaria", _desfecho("errado"), principal=True),
            Metrica("lacuna", "binaria", _desfecho("absteve_se")),
            Metrica("valores_sem_fonte", "binaria", _sem_fonte),
            Metrica("frase_sinalizada", "binaria", _frase_sinalizada),
        ),
    ),
    Comparacao(
        "H2a",
        "H2",
        "completo",
        "recuperacao_forcada",
        (
            Metrica(
                "juiz_interveio", "binaria", _juiz_interveio, principal=True, casos=_INTERPRETATIVAS
            ),
            Metrica("fidelidade", "continua", _fidelidade, casos=_INTERPRETATIVAS),
            *_custo(_FACTUAIS),
            # Controlo: não pode piorar em nenhuma configuração.
            Metrica("acerto_numerico", "binaria", _desfecho("correto")),
        ),
    ),
    # H3: os três degraus da ablação, cada um isola UMA variável (§7.1).
    *(
        Comparacao(
            f"H3 {base}→{trat}",
            "H3",
            base,
            trat,
            (
                Metrica(
                    "recall3_normalizado",
                    "continua",
                    _recuperacao(lambda q: metricas_recuperacao.capped_recall_at_k(q, 3)),
                    fonte="recuperacao",
                    principal=True,
                ),
                Metrica(
                    "recall10",
                    "continua",
                    _recuperacao(lambda q: metricas_recuperacao.recall_at_k(q, 10)),
                    fonte="recuperacao",
                ),
                Metrica(
                    "recall3",
                    "continua",
                    _recuperacao(lambda q: metricas_recuperacao.recall_at_k(q, 3)),
                    fonte="recuperacao",
                ),
                Metrica(
                    "mrr",
                    "continua",
                    _recuperacao(metricas_recuperacao.mrr),
                    fonte="recuperacao",
                ),
                Metrica(
                    "hit3",
                    "binaria",
                    _recuperacao(lambda q: metricas_recuperacao.hit_at_k(q, 3)),
                    fonte="recuperacao",
                ),
                Metrica("juiz_interveio", "binaria", _juiz_interveio),
                Metrica("fidelidade", "continua", _fidelidade),
                Metrica("latencia_p50_s", "continua", _latencia, estatistica="p50"),
            ),
            casos=_INTERPRETATIVAS,
        )
        for base, trat in (("C0", "C1"), ("C1", "C2"), ("C2", "C3"))
    ),
)

# --------------------------------------------------------------------------
# Execução
# --------------------------------------------------------------------------


def valores_por_caso(registos: Sequence[dict], casos: dict[str, dict], m: Metrica) -> dict:
    """{id: valor do caso} para uma métrica, já resumido sobre as repetições.
    Os registos não avaliados (429, fonte em baixo) não entram."""
    corridas: dict[str, list] = {}
    for r in registos:
        if r.get("nao_avaliado"):
            continue
        caso = casos.get(r["id"], {})
        corridas.setdefault(r["id"], []).append(m.extrair(r, caso))
    return {cid: v for cid, vs in corridas.items() if (v := por_caso(vs, m.tipo)) is not None}


def comparar(
    base: dict[str, float], trat: dict[str, float], m: Metrica, ids: set[str] | None
) -> dict | None:
    comuns = sorted(set(base) & set(trat) & (ids if ids is not None else set(base)))
    if not comuns:
        return None
    pares = [(base[i], trat[i]) for i in comuns]
    diff, baixo, alto = bootstrap_diferenca(pares, m.estatistica)
    saida = {
        "metrica": m.nome,
        "principal": m.principal,
        "n": len(comuns),
        "base": _estatistica([b for b, _ in pares], m.estatistica),
        "tratamento": _estatistica([t for _, t in pares], m.estatistica),
        "diferenca": diff,
        "ic95": [baixo, alto],
    }
    if m.tipo == "binaria":
        b = sum(1 for x, y in pares if y == 1 and x == 0)
        c = sum(1 for x, y in pares if x == 1 and y == 0)
        saida |= {"b": b, "c": c, "p": mcnemar_exato(b, c)}
    return saida


def analisar(
    condicoes: dict[str, list[dict]],
    casos: dict[str, dict],
    excluir: set[str] = frozenset(),
    recuperacao: dict[str, list[dict]] | None = None,
) -> list[dict]:
    """Cada métrica lê da sua fonte; uma métrica cujas duas condições não estão
    nessa fonte é saltada (as outras da mesma hipótese correm na mesma)."""
    fontes = {"corrida": condicoes, "recuperacao": recuperacao or {}}
    resultados = []
    for comp in COMPARACOES:
        for m in comp.metricas:
            registos = fontes[m.fonte]
            if comp.base not in registos or comp.tratamento not in registos:
                continue
            filtro = m.casos or comp.casos
            ids = {
                i for i, c in casos.items() if (filtro is None or filtro(c)) and i not in excluir
            }
            base = valores_por_caso(registos[comp.base], casos, m)
            trat = valores_por_caso(registos[comp.tratamento], casos, m)
            if (r := comparar(base, trat, m, ids)) is not None:
                resultados.append({"hipotese": comp.hipotese, "familia": comp.familia, **r})
    # Holm por família, só nas principais com teste.
    for familia in {r["familia"] for r in resultados}:
        principais = [r for r in resultados if r["familia"] == familia and r["principal"]]
        com_p = [r for r in principais if "p" in r]
        for r, p in zip(com_p, holm([r["p"] for r in com_p]), strict=True):
            r["p_holm"] = p
    return resultados


def descritivas_h2(registos: Sequence[dict]) -> dict:
    """H2b (ciclos limitados) e H2c (recusa e recuperação): sem condição
    alternativa, só distribuição — ADR 214 e 215."""
    medidos = [r for r in registos if not r.get("nao_avaliado")]
    chamadas = sorted(len(r.get("tools") or []) for r in medidos)
    recusas = [x for r in medidos for x in (r.get("recusas") or [])]
    return {
        "H2b": {
            "chamadas_por_caso": {
                "p50": _estatistica(chamadas, "p50") if chamadas else None,
                "p95": _estatistica(chamadas, "p95") if chamadas else None,
                "max": max(chamadas, default=None),
            },
            "motivos_terminais": dict(
                Counter(r.get("motivo_terminal") for r in medidos if r.get("motivo_terminal"))
            ),
        },
        "H2c": {
            "casos_com_recusa": sum(1 for r in medidos if r.get("recusas")),
            "recusas": len(recusas),
            "por_motivo": dict(Counter(x.get("reason") for x in recusas)),
            "desfecho": dict(Counter(x.get("outcome") for x in recusas)),
        },
    }


def _casos(caminhos: Sequence[str]) -> dict[str, dict]:
    casos = {}
    for c in caminhos:
        dados = yaml.safe_load(pathlib.Path(c).read_text())
        for caso in dados["cases"] if isinstance(dados, dict) else dados:
            casos[caso["id"]] = caso
    return casos


def _tocados(caminho: str) -> set[str]:
    dados = yaml.safe_load(pathlib.Path(caminho).read_text())
    return {x["id"] for lista in dados.values() for x in lista}


def _linha(r: dict) -> str:
    p = f"p={r['p']:.4f}" if "p" in r else ""
    if "p_holm" in r:
        p += f" holm={r['p_holm']:.4f}"
    marca = "*" if r["principal"] else " "
    return (
        f"  {marca}{r['metrica']:22s} n={r['n']:3d}  {r['base']:.3f} → {r['tratamento']:.3f}"
        f"  Δ={r['diferenca']:+.3f} [{r['ic95'][0]:+.3f}, {r['ic95'][1]:+.3f}]  {p}"
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cond", action="append", default=[], help="nome=caminho.json")
    ap.add_argument(
        "--recuperacao",
        action="append",
        default=[],
        help="C0=caminho.json, do scripts/thesis/measure_h3.py (métricas de recuperação da H3)",
    )
    ap.add_argument("--datasets", default="evals/retido1_dataset.yaml,evals/retido2_dataset.yaml")
    ap.add_argument("--tocados", default="evals/casos_tocados.yaml")
    ap.add_argument("--saida")
    args = ap.parse_args()

    condicoes = {}
    for par in args.cond:
        nome, caminho = par.split("=", 1)
        # Repetir o nome junta ficheiros (retido 1 + retido 2, por partes).
        condicoes.setdefault(nome, []).extend(json.loads(pathlib.Path(caminho).read_text()))
    recuperacao = {}
    for par in args.recuperacao:
        nome, caminho = par.split("=", 1)
        recuperacao.setdefault(nome, []).extend(json.loads(pathlib.Path(caminho).read_text()))
    casos = _casos(args.datasets.split(","))
    tocados = _tocados(args.tocados)

    fontes = {"corrida": condicoes, "recuperacao": recuperacao}
    em_falta = {
        f"{c.hipotese} {m.nome} ({c.base} vs {c.tratamento}, {m.fonte})"
        for c in COMPARACOES
        for m in c.metricas
        if c.base not in fontes[m.fonte] or c.tratamento not in fontes[m.fonte]
    }
    for falta in sorted(em_falta):
        print(f"saltada, faltam condições: {falta}")

    saida = {
        "todos": analisar(condicoes, casos, recuperacao=recuperacao),
        "sem_tocados": analisar(condicoes, casos, excluir=tocados, recuperacao=recuperacao),
        "descritivas": {nome: descritivas_h2(rs) for nome, rs in condicoes.items()},
    }
    for rotulo in ("todos", "sem_tocados"):
        print(f"\n=== {rotulo} ===")
        hipotese = None
        for r in saida[rotulo]:
            if r["hipotese"] != hipotese:
                hipotese = r["hipotese"]
                print(hipotese)
            print(_linha(r))
    if args.saida:
        pathlib.Path(args.saida).write_text(json.dumps(saida, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

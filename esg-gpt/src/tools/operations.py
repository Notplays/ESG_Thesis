"""As operações derivadas que NÃO precisam de código gerado.

PORQUE EXISTE. Medido (docs/thesis/latencia_decomposicao.md): o `run_analysis`
custa ~36s por chamada e o contentor Docker custa 0.85s — os outros 35 segundos
são a chamada ao LLM que escreve o código. Numa pergunta derivada isso é mais de
um terço do turno inteiro, e é a peça mais caraperguntada de todo o sistema.

As operações que as perguntas derivadas desta tese pedem são poucas e conhecidas:
diferença, rácio, variação percentual, média, CAGR, índice sobre uma base. Todas
se escrevem numa linha de Python. Gerar código para elas é pagar 35 segundos e
um contentor para calcular `(b - a) / a * 100`.

O QUE ISTO NÃO SUBSTITUI. A biblioteca cobre o que está aqui; o que não estiver
continua a ir ao `run_analysis`, pelo que não se perde generalidade nenhuma.
É esse o desenho — biblioteca primeiro, código gerado como recurso.

O QUE SE GANHA ALÉM DO TEMPO, e para a tese vale mais: o servidor passa a saber
QUAL operação correu. Hoje recebe um `output` opaco e só o pode confrontar pelo
valor; com a operação declarada, uma `difference` sobre dois países É
estruturalmente uma relação, e as verificações do ADR 259 deixam de depender de
o modelo descrever bem o que fez.

ORDEM DOS INPUTS. As operações assimétricas leem-nos pela ORDEM em que o modelo
os declara: o primeiro é o "de"/numerador, o segundo é o "para"/denominador. É a
mesma informação que ele já tinha de acertar ao escrever o código, e fica visível
no `formula_with_values` para auditoria.
"""

from collections.abc import Callable
from dataclasses import dataclass


class OperacaoInvalida(ValueError):
    """Aridade errada, divisão por zero, anos em falta. Nunca um valor a sair
    errado em silêncio: a mensagem vai ao modelo e ele corrige ou muda de
    caminho, exactamente como no `capability_gap` do `run_analysis`."""


@dataclass(frozen=True)
class Operacao:
    """Uma operação: o que calcula, quantos inputs quer, e como se escreve.

    A `formula` é a notação com nomes e a `formula_com_valores` a mesma com os
    números — as duas existem porque o `report` já as usa para a linhagem, e
    aqui saem EXACTAS em vez de descritas pelo modelo."""

    nome: str
    descricao: str
    minimo: int
    maximo: int | None
    formula: str
    calcular: Callable[[list[float], list[int | None]], float]
    precisa_de_anos: bool = False


def _variacao_percentual(v: list[float], _anos: list[int | None]) -> float:
    if v[0] == 0:
        raise OperacaoInvalida(
            "percent_change needs a non-zero first value: a change relative to "
            "zero is undefined. Report the two values side by side instead."
        )
    return (v[1] - v[0]) / v[0] * 100


def _racio(v: list[float], _anos: list[int | None]) -> float:
    if v[1] == 0:
        raise OperacaoInvalida(
            "ratio needs a non-zero second value (the denominator). Report the "
            "two values side by side instead."
        )
    return v[0] / v[1]


def _indice_sobre_base(v: list[float], _anos: list[int | None]) -> float:
    if v[0] == 0:
        raise OperacaoInvalida(
            "index_to_base needs a non-zero base value. Report the values side by side instead."
        )
    return v[1] / v[0] * 100


def _cagr(v: list[float], anos: list[int | None]) -> float:
    if anos[0] is None or anos[1] is None:
        raise OperacaoInvalida(
            "cagr needs the year of each input: the growth rate depends on how "
            "many years separate them. Give year on both inputs."
        )
    span = anos[1] - anos[0]
    if span <= 0:
        raise OperacaoInvalida(
            "cagr needs the inputs in chronological order, earliest first, and "
            f"the two years must differ (got {anos[0]} and {anos[1]})."
        )
    if v[0] <= 0 or v[1] <= 0:
        raise OperacaoInvalida(
            "cagr needs both values positive: a compound rate over a sign change "
            "is undefined. Report the two values side by side instead."
        )
    return ((v[1] / v[0]) ** (1 / span) - 1) * 100


OPERACOES: dict[str, Operacao] = {
    "difference": Operacao(
        nome="difference",
        descricao="first minus second, in the unit of the inputs",
        minimo=2,
        maximo=2,
        formula="a - b",
        calcular=lambda v, _: v[0] - v[1],
    ),
    "ratio": Operacao(
        nome="ratio",
        descricao="first divided by second; use it for per-capita and per-GDP figures",
        minimo=2,
        maximo=2,
        formula="a / b",
        calcular=_racio,
    ),
    "percent_change": Operacao(
        nome="percent_change",
        descricao="change from the first to the second, as a percentage of the first",
        minimo=2,
        maximo=2,
        formula="(b - a) / a * 100",
        calcular=_variacao_percentual,
    ),
    "mean": Operacao(
        nome="mean",
        descricao="arithmetic mean of every input",
        minimo=2,
        maximo=None,
        formula="sum(values) / n",
        calcular=lambda v, _: sum(v) / len(v),
    ),
    "cagr": Operacao(
        nome="cagr",
        descricao=(
            "compound annual growth rate between the first and the second, in "
            "percent per year; both inputs need their year"
        ),
        minimo=2,
        maximo=2,
        formula="((b / a) ** (1 / (year_b - year_a)) - 1) * 100",
        calcular=_cagr,
        precisa_de_anos=True,
    ),
    "index_to_base": Operacao(
        nome="index_to_base",
        descricao="the second as an index of the first, where the first is 100",
        minimo=2,
        maximo=None,
        formula="b / a * 100",
        calcular=_indice_sobre_base,
    ),
}


def calcular(nome: str, valores: list[float], anos: list[int | None]) -> tuple[float, str]:
    """(resultado, fórmula com os valores) — ou levanta `OperacaoInvalida`.

    Puro: nenhum estado, nenhuma rede, nenhum contentor. É o que permite
    testá-lo exaustivamente sem um LLM e sem Docker, e é por isso que o núcleo
    vive aqui e não dentro do manípulo da ferramenta.
    """
    operacao = OPERACOES.get(nome)
    if operacao is None:
        raise OperacaoInvalida(
            f"unknown operation {nome!r}. Available: {', '.join(sorted(OPERACOES))}. "
            "For anything else, use run_analysis."
        )
    if len(valores) < operacao.minimo or (
        operacao.maximo is not None and len(valores) > operacao.maximo
    ):
        esperado = (
            f"exactly {operacao.minimo}"
            if operacao.maximo == operacao.minimo
            else f"at least {operacao.minimo}"
        )
        raise OperacaoInvalida(f"{nome} needs {esperado} inputs, got {len(valores)}.")
    resultado = operacao.calcular(valores, anos)
    return resultado, _com_valores(operacao, valores, anos)


def _com_valores(operacao: Operacao, valores: list[float], anos: list[int | None]) -> str:
    """A fórmula com os números dentro, para a linhagem e para a auditoria.

    EXACTA, e é a diferença face ao caminho do código gerado: ali o
    `formula_with_values` é o que o modelo DIZ que fez, aqui é o que o servidor
    fez. Um leitor pode refazer a conta à mão a partir desta linha."""
    if operacao.nome == "mean":
        return f"({' + '.join(str(v) for v in valores)}) / {len(valores)}"
    if operacao.nome == "cagr":
        return f"(({valores[1]} / {valores[0]}) ** (1 / ({anos[1]} - {anos[0]})) - 1) * 100"
    a, b = valores[0], valores[1]
    return {
        "difference": f"{a} - {b}",
        "ratio": f"{a} / {b}",
        "percent_change": f"({b} - {a}) / {a} * 100",
        "index_to_base": f"{b} / {a} * 100",
    }[operacao.nome]

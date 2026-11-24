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

import re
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
    # O que um resultado MAIOR diz sobre a quantidade medida: que ela subiu
    # ("aumento"), que desceu ("diminuicao"), ou nada, porque a operação não
    # mede uma mudança (None — um rácio e uma média não sobem nem descem).
    #
    # Existe porque é a informação que o modelo lia errado. Medido no D-02: com
    # `difference` chamou "a maior queda" ao número mais NEGATIVO, quando
    # `2015 - 2020` negativo significa que a perda SUBIU; e noutra corrida, com
    # `percent_change`, chamou "decrease" a +74.98%. O sentido depende da
    # fórmula, a fórmula é do servidor, logo o sentido é do servidor. Pedir ao
    # modelo que o leia é pedir-lhe a única parte que ele erra — e a ADR 266
    # mediu 8 corridas e 8 conclusões erradas sobre números certos.
    maior_significa: str | None = None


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
    # O valor COMO ESTÁ, que não é uma conta e é um membro legítimo de uma
    # biblioteca de operações. Existe para a comparação entre ANOS de uma
    # série: "em que ano caiu mais" dá um candidato por ano com UM ponto cada,
    # e sem isto nenhuma operação se aplicava — `_operacao_comum` devolvia None
    # e o vencedor não era eleito (ADR 273).
    #
    # `maior_significa=None` de propósito: um valor único não tem direcção de
    # mudança, logo só `highest`/`lowest` fazem sentido sobre ele, e os
    # critérios de mudança ficam estruturalmente de fora.
    "identity": Operacao(
        nome="identity",
        descricao="the value as it stands, in the unit it is published in",
        minimo=1,
        maximo=1,
        formula="a",
        calcular=lambda v, _: v[0],
        maior_significa=None,
    ),
    "difference": Operacao(
        nome="difference",
        descricao="first minus second, in the unit of the inputs",
        minimo=2,
        maximo=2,
        formula="a - b",
        calcular=lambda v, _: v[0] - v[1],
        maior_significa="diminuicao",
    ),
    # A DISTÂNCIA entre dois valores, sem sinal (ADR 366). "Quantos pontos
    # separam o Egito de Marrocos" não tem ordem: medido no retido (HD-11,
    # HD-12), a `difference` respondia −16.55 porque o primeiro país nomeado era
    # o menor. `maior_significa=None`, como a `identity`: uma distância não tem
    # direcção de mudança.
    "gap": Operacao(
        nome="gap",
        descricao=(
            "how far apart two values are, never negative, in the unit of the "
            "inputs; use it when the question asks how much separates two values "
            "without asking which is higher"
        ),
        minimo=2,
        maximo=2,
        formula="abs(a - b)",
        calcular=lambda v, _: abs(v[0] - v[1]),
        maior_significa=None,
    ),
    # A diferença AO LONGO DO TEMPO: fim menos início (ADR 305). A `difference`
    # é "primeiro menos segundo", que é certa entre países — segue a ordem da
    # pergunta, "o Chile do que a Bolívia" — e errada no tempo, onde o servidor
    # passa os anos por ordem: medido no N-13, "quantos pontos AUMENTOU de 18.1
    # para 31.3" saiu −13.2. O sinal de "maior" vem com ela (`aumento`), e por
    # isso "a maior queda" continua a eleger o mesmo candidato.
    "change": Operacao(
        nome="change",
        descricao="the later value minus the earlier one, in the unit of the inputs",
        minimo=2,
        maximo=2,
        formula="b - a",
        calcular=lambda v, _: v[1] - v[0],
        maior_significa="aumento",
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
        maior_significa="aumento",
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
        maior_significa="aumento",
    ),
    "index_to_base": Operacao(
        nome="index_to_base",
        descricao="the second as an index of the first, where the first is 100",
        minimo=2,
        # DOIS, e não `None` como estava (ADR 286). O `_indice_sobre_base` lê
        # `v[0]` e `v[1]` e mais nada, pelo que um `maximo` aberto fazia a
        # operação aceitar inputs que ignorava EM SILÊNCIO.
        #
        # Medido ao vivo no D-08: a janela "de 2000 até ao último ano" deu-lhe
        # os 24 anos da série, ele calculou 2001 sobre 2000 — 95.503 — e a
        # resposta saiu `verified` com esse número, a dizer que era o índice de
        # 2022. O defeito é anterior à janela: `maximo=None` descrevia mal o
        # que a função faz.
        maximo=2,
        formula="b / a * 100",
        calcular=_indice_sobre_base,
        maior_significa="aumento",
    ),
}


def sem_a_distancia_repetida(nomes: list[str] | set[str]) -> list[str]:
    """As operações que reproduzem um valor, sem a `gap` quando outra também o faz.

    A distância sem sinal é a `difference` ou a `change` com o sinal tirado: quando
    uma delas reproduz o mesmo número, são a mesma conta, e contá-las como duas
    tornava ambígua uma escolha que não o é (ADR 366)."""
    nomes = list(nomes)
    if "gap" in nomes and len(nomes) > 1:
        nomes.remove("gap")
    return nomes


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
    if operacao.nome == "identity":
        # Antes do desempacotamento de DOIS valores abaixo: com um input só, o
        # `valores[1]` levanta IndexError, que não é `OperacaoInvalida` e por
        # isso atravessava o try/except do `_operacao_comum`.
        return str(valores[0])
    if operacao.nome == "mean":
        return f"({' + '.join(str(v) for v in valores)}) / {len(valores)}"
    if operacao.nome == "cagr":
        return f"(({valores[1]} / {valores[0]}) ** (1 / ({anos[1]} - {anos[0]})) - 1) * 100"
    a, b = valores[0], valores[1]
    return {
        "difference": f"{a} - {b}",
        "gap": f"abs({a} - {b})",
        "change": f"{b} - {a}",
        "ratio": f"{a} / {b}",
        "percent_change": f"({b} - {a}) / {a} * 100",
        "index_to_base": f"{b} / {a} * 100",
    }[operacao.nome]


# Os critérios que o modelo pode pedir, escritos sobre a QUANTIDADE e nunca
# sobre o sinal do resultado. É a diferença que faz esta estrutura funcionar:
# "a maior queda" é uma pergunta sobre a perda de floresta, que o modelo sabe
# fazer, e "o valor mais negativo" é uma pergunta sobre a fórmula, que ele erra.
# Operações que servem a SELECÇÃO e não são para pedir. "Calcula o valor como
# está" não é um pedido com sentido para quem chama uma ferramenta de cálculo; o
# `identity` existe para o selector poder comparar candidatos de um ponto só
# (ADR 273). O schema do `compute` desconta-as.
# `change` também: é o SERVIDOR que a escolhe quando a conta é ao longo do tempo
# (ADR 305), e a pergunta continua a declarar `difference`.
INTERNAS: frozenset[str] = frozenset({"identity", "change"})

CRITERIOS: dict[str, str] = {
    "largest_increase": "the candidate whose quantity rose the most",
    "largest_decrease": "the candidate whose quantity fell the most",
    "highest": "the candidate with the largest computed result",
    "lowest": "the candidate with the smallest computed result",
}

# Para cada critério de MUDANÇA, o extremo que o responde conforme o que um
# resultado maior significa. Esta tabela é a peça que estava na cabeça do
# modelo: tem quatro entradas, escreve-se uma vez e testa-se.
_EXTREMO: dict[tuple[str, str], str] = {
    ("largest_increase", "aumento"): "max",
    ("largest_increase", "diminuicao"): "min",
    ("largest_decrease", "aumento"): "min",
    ("largest_decrease", "diminuicao"): "max",
}


@dataclass(frozen=True)
class Selecao:
    """Quem ganhou, com que valor, e o que foi comparado.

    `vencedores` é uma lista porque um empate é um resultado e não um erro:
    escolher um dos dois em silêncio seria inventar uma ordem que os dados não
    têm. Com dois nomes lá dentro, a resposta diz que empataram."""

    vencedores: list[str]
    resultados: dict[str, float]
    formulas: dict[str, str]
    criterio: str
    extremo: str


def selecionar(
    nome: str,
    candidatos: dict[str, tuple[list[float], list[int | None]]],
    criterio: str,
) -> Selecao:
    """Aplica a operação a cada candidato e diz qual deles o critério elege.

    O servidor decide o vencedor. O modelo declara o que quer saber — "a maior
    queda" — e os pontos de cada candidato; não declara o sinal, não declara o
    extremo, e não lê o resultado para concluir. É a mesma transferência que as
    moradas fizeram aos números: o modelo aponta, o servidor lê.

    A razão está medida (ADR 266). No D-02 e no D-08, oito corridas citaram
    valores certos e verificados e as oito elegeram o candidato errado — uma
    delas a escrever "Angola: -86268 (2015 minus 2020)" debaixo de "the largest
    drop", com a fórmula certa e o sinal ao contrário.
    """
    if criterio not in CRITERIOS:
        raise OperacaoInvalida(f"unknown criterion {criterio!r}; use one of {sorted(CRITERIOS)}.")
    if nome not in OPERACOES:
        raise OperacaoInvalida(f"unknown operation {nome!r}; use one of {sorted(OPERACOES)}.")
    if len(candidatos) < 2:
        raise OperacaoInvalida(
            "a selection needs at least two candidates: with one there is nothing "
            "to compare, and the answer is that one value."
        )

    operacao = OPERACOES[nome]
    if criterio in ("largest_increase", "largest_decrease"):
        if operacao.maior_significa is None:
            raise OperacaoInvalida(
                f"{nome!r} does not measure a change, so {criterio!r} has no meaning "
                f"over it. Use 'highest' or 'lowest' for the computed value itself, "
                f"or percent_change/difference to measure the change first."
            )
        extremo = _EXTREMO[(criterio, operacao.maior_significa)]
    else:
        extremo = "max" if criterio == "highest" else "min"

    resultados: dict[str, float] = {}
    formulas: dict[str, str] = {}
    for rotulo, (valores, anos) in candidatos.items():
        resultados[rotulo], formulas[rotulo] = calcular(nome, valores, anos)

    alvo = (max if extremo == "max" else min)(resultados.values())
    vencedores = sorted(r for r, v in resultados.items() if v == alvo)
    return Selecao(
        vencedores=vencedores,
        resultados=resultados,
        formulas=formulas,
        criterio=criterio,
        extremo=extremo,
    )


# --------------------------------------------------------------------------
# A UNIDADE de um resultado (ADR 330)
# --------------------------------------------------------------------------
# O servidor sabe-a sem perguntar a ninguém: a do indicador vem do nome do
# catálogo, entre parênteses, por convenção do Banco Mundial ("… (Mt CO2e)",
# "… (% of population)"), e a de uma conta deriva da operação. Medido no D-05:
# "0,00233% ao ano" quando era 0,233% — a unidade de uma conta nunca era dita.

_ENTRE_PARENTESES = re.compile(r"\(([^()]*)\)\s*$")


def unidade_do_nome(nome: str | None) -> str | None:
    """A unidade que o nome do indicador traz no fim, entre parênteses."""
    if not nome:
        return None
    m = _ENTRE_PARENTESES.search(nome.strip())
    return m.group(1).strip() if m and m.group(1).strip() else None


def e_percentagem(unidade: str | None) -> bool:
    return bool(unidade) and unidade.lstrip().startswith("%")


def unidade_do_resultado(operacao: str, unidades: list[str | None]) -> str | None:
    """A unidade do resultado de `operacao` sobre inputs com estas unidades.

    None quando não se sabe — nunca uma unidade adivinhada."""
    distintas = {u for u in unidades if u}
    unica = distintas.pop() if len(distintas) == 1 and all(unidades) else None
    if operacao == "percent_change":
        return "%"
    if operacao == "cagr":
        return "% per year"
    if operacao == "index_to_base":
        return "index (base = 100)"
    if operacao in ("change", "difference", "gap"):
        if unica is None:
            return None
        return "percentage points" if e_percentagem(unica) else unica
    if operacao in ("mean", "identity"):
        return unica
    if operacao == "ratio":
        return "times" if unica is not None else None
    return None

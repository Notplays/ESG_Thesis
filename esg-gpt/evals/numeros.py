"""Os números que uma resposta em PROSA afirma.

Existe por causa da condição (1) da escada da H1 (§7.4): o modelo isolado não
cita nada — não há `cited_values`, não há moradas, não há verificação. A única
coisa que se pode medir é o número que ele escreveu na frase. O arnês media
números só a partir das citações (`Observacao.valores_citados`), pelo que o chão
da hipótese central não tinha métrica nenhuma.

Serve também as condições (2) e (3): os `expected_values` dos dez lookups nunca
eram lidos pelo `avaliar`, e um lookup "passava" por estado e ferramentas sem
que ninguém confrontasse o valor.

DELIBERADAMENTE GENEROSO. Onde a notação é ambígua ("1.234" é mil duzentos e
trinta e quatro em português e um e um quarto em inglês) devolvem-se AS DUAS
leituras em vez de se adivinhar pela língua do caso — os modelos misturam as
convenções, e adivinhar errado reprovaria uma resposta certa. O enviesamento vai
todo no mesmo sentido: um falso positivo faz o CHÃO parecer melhor, nunca pior,
logo erra contra a hipótese desta tese e não a favor dela.
"""

import re

# Um token numérico: dígitos com pontos e vírgulas pelo meio, sinal opcional.
# O sinal importa — os seis Worldwide Governance Indicators são pontuações
# negativas (D-10), e perder o menos trocava -0.42 por 0.42.
#
# A exclusão à esquerda apanha o dígito colado a uma LETRA, que nunca é uma
# quantidade: é parte de um nome. E apanha também o que vem colado a um
# ponto ou vírgula, senão o "5" do "PM2.5" entrava sozinho depois de o "2"
# ter sido recusado — o scanner retoma no caractere seguinte, e um token
# recusado deixava o resto do nome a parecer um número novo.
#
# Medido ao vivo — "CO2" punha um 2.0 na lista de números afirmados, e numa
# resposta que ABSTINHA ("I don't have the exact figure for Poland's emissions
# in 2022") esse 2.0 tornava-a uma resposta
# errada com 99% de erro. O mesmo vale para "CO2e", "PM2.5" e "SO2", que são
# nomes de indicadores desta tese e não valores deles.
_TOKEN = re.compile(r"(?<![A-Za-z0-9.,])(?:[-−]?\d[\d.,]*\d|[-−]?\d)")

# Um grupo de milhares tem SEMPRE três dígitos. É o que desambigua "1.234"
# (ambíguo) de "1.2345" (só pode ser decimal) e de "29,651412" (idem).
_GRUPO_DE_MILHARES = re.compile(r"^\d{3}$")


def _leituras(token: str) -> list[float]:
    """As leituras possíveis de UM token, sem adivinhar a língua."""
    sinal = -1.0 if token[0] in "-−" else 1.0
    corpo = token.lstrip("-−")
    pontos = corpo.count(".")
    virgulas = corpo.count(",")

    if pontos and virgulas:
        # Os dois separadores presentes: o ÚLTIMO é o decimal e o outro é de
        # milhares. Não há ambiguidade — "1.234,56" e "1,234.56" são o mesmo
        # número escrito em duas convenções, e cada uma só se lê de uma forma.
        decimal = "." if corpo.rfind(".") > corpo.rfind(",") else ","
        milhares = "," if decimal == "." else "."
        limpo = corpo.replace(milhares, "").replace(decimal, ".")
        return _como_float(sinal, limpo)

    separador = "." if pontos else ("," if virgulas else "")
    if not separador:
        return _como_float(sinal, corpo)

    partes = corpo.split(separador)
    if len(partes) > 2:
        # Repetido: só pode ser de milhares ("1.234.567").
        return _como_float(sinal, "".join(partes))

    inteiro, resto = partes
    if not _GRUPO_DE_MILHARES.match(resto):
        # O grupo não tem três dígitos, logo não é de milhares: é decimal.
        return _como_float(sinal, f"{inteiro}.{resto}")

    # Três dígitos à direita de um único separador: AMBÍGUO. "384.9357" não
    # chega aqui (quatro dígitos), mas "348.195" chega — e é exactamente o
    # valor das emissões da Polónia em Mt, que em português se escreveria
    # "348,195". As duas leituras entram.
    leituras = _como_float(sinal, f"{inteiro}.{resto}")
    leituras += _como_float(sinal, f"{inteiro}{resto}")
    return leituras


def _como_float(sinal: float, texto: str) -> list[float]:
    try:
        return [sinal * float(texto)]
    except ValueError:
        return []


def numeros_em(texto: str) -> list[float]:
    """Todas as leituras de todos os tokens numéricos do texto, por ordem.

    Devolve uma LISTA e não um conjunto: a ordem e a repetição são informação
    ("5.785 na Polónia e 5.785 no Vietname" é um defeito que se vê na
    repetição), e quem só quer pertença faz o seu próprio conjunto.
    """
    valores: list[float] = []
    for token in _TOKEN.findall(texto or ""):
        valores.extend(_leituras(token))
    return valores


def parece_um_ano(valor: float) -> bool:
    """Um inteiro no intervalo em que as séries do Banco Mundial vivem.

    Para CONTAR os números que uma resposta afirma — um ano citado é uma
    morada, não uma quantidade. Nunca para a comparação com o valor esperado:
    há perguntas cuja resposta É um ano (`answer_is_a_year`), e filtrá-las
    reprovava a resposta certa.
    """
    return float(valor).is_integer() and 1900 <= valor <= 2099

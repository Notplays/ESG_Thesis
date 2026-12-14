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

import math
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


def _textos(token: str) -> list[str]:
    """As mesmas leituras do `_leituras`, como texto com ponto decimal — para
    saber quantas casas o modelo ESCREVEU, que o float perde ("90.0" e "90")."""
    sinal = "-" if token[0] in "-−" else ""
    corpo = token.lstrip("-−")
    pontos, virgulas = corpo.count("."), corpo.count(",")
    if pontos and virgulas:
        decimal = "." if corpo.rfind(".") > corpo.rfind(",") else ","
        milhares = "," if decimal == "." else "."
        return [sinal + corpo.replace(milhares, "").replace(decimal, ".")]
    separador = "." if pontos else ("," if virgulas else "")
    if not separador:
        return [sinal + corpo]
    partes = corpo.split(separador)
    if len(partes) > 2:
        return [sinal + "".join(partes)]
    inteiro, resto = partes
    if not _GRUPO_DE_MILHARES.match(resto):
        return [f"{sinal}{inteiro}.{resto}"]
    return [f"{sinal}{inteiro}.{resto}", f"{sinal}{inteiro}{resto}"]


def numeros_com_casas(texto: str) -> list[tuple[float, int, int]]:
    """(valor, casas decimais escritas, algarismos significativos) de cada
    leitura de cada token — o que a regra do arredondamento precisa (ADR 397)."""
    saida: list[tuple[float, int, int]] = []
    for token in _TOKEN.findall(texto or ""):
        for t in _textos(token):
            try:
                valor = float(t)
            except ValueError:
                continue
            casas = len(t.split(".")[1]) if "." in t else 0
            significativos = len(t.lstrip("-").replace(".", "").lstrip("0"))
            saida.append((valor, casas, significativos))
    return saida


def bate_arredondado(esperado: float, escritos: list[tuple[float, int, int]]) -> bool:
    """O valor da fonte, arredondado às casas que o modelo escreveu, é algum dos
    números escritos? (ADR 397)

    Para os braços em que o modelo escreve o número na prosa (o isolado e a
    condição (2) da escada): "15.42" para 15.416666 é a fonte arredondada, e
    contá-lo como erro mediria o arredondamento e não a resposta. "15.24" e
    "15.4" para 15.46 continuam errados. Um número de UM algarismo significativo
    não conta: o "5" de "under-5" bateria com qualquer valor entre 4,5 e 5,5.

    Duas folgas que a prosa precisa e a citação não, as duas medidas na corrida
    da ADR 397:
    - o SINAL: na prosa ele vai no verbo ("caíram 3.73%" para −3,729), que é o
      que o prompt pede. Compara-se o valor absoluto; um sentido trocado
      ("aumentaram" numa descida) fica para a leitura à mão.
    - a ESCALA: uma potência de dez exata, como o `_potencia_de_dez` aceita nas
      citações ("6.78 toneladas por habitante" contra 6776378,3 no dataset),
      com o arredondamento aplicado depois de reescalar."""
    if esperado == 0:
        return any(v == 0 for v, _, s in escritos if s >= 1)
    for valor, casas, significativos in escritos:
        if significativos < 2 or valor == 0:
            continue
        expoente = round(math.log10(abs(esperado) / abs(valor)))
        reescalado = abs(esperado) / 10**expoente
        # Meia unidade da última casa escrita, com folga de vírgula flutuante: o
        # mesmo que arredondar, sem escolher a regra do empate (30.5 → 30 ou 31).
        if abs(reescalado - abs(valor)) <= 0.5 * 10**-casas * (1 + 1e-9):
            return True
    return False


def parece_um_ano(valor: float) -> bool:
    """Um inteiro no intervalo em que as séries do Banco Mundial vivem.

    Para CONTAR os números que uma resposta afirma — um ano citado é uma
    morada, não uma quantidade. Nunca para a comparação com o valor esperado:
    há perguntas cuja resposta É um ano (`answer_is_a_year`), e filtrá-las
    reprovava a resposta certa.
    """
    return float(valor).is_integer() and 1900 <= valor <= 2099


# --------------------------------------------------------------------------
# Valores sem fonte — os "valores inventados" da H1 (§7.1)
# --------------------------------------------------------------------------
#
# Um número da resposta que não existe em resultado nenhum de ferramenta, nos
# excertos recuperados, nem na própria pergunta. Medido A POSTERIORI sobre a
# prosa final, com a mesma régua em todas as condições da escada.
#
# DELIBERADAMENTE GENEROSO, como o resto deste módulo: um número conta como tendo
# fonte se ALGUMA leitura dele for ALGUM valor da fonte arredondado (0 a 6 casas),
# em alguma escala de potência de dez usual (percentagem, milhares, milhões, mil
# milhões). Um inteiro pequeno encontra quase sempre uma fonte — o erro vai para
# o lado de NÃO contar uma invenção, igual nas condições comparadas.

_CASAS = range(7)
_ESCALAS = (0, 2, -2, 3, -3, 6, -6, 9, -9, 12, -12)


def numeros_da_fonte(obj: object) -> list[float]:
    """Todos os números de uma estrutura (resultado de ferramenta, excertos):
    os valores numéricos e os que aparecem escritos em texto."""
    saida: list[float] = []
    pilha = [obj]
    while pilha:
        atual = pilha.pop()
        if isinstance(atual, bool) or atual is None:
            continue
        if isinstance(atual, int | float):
            if math.isfinite(atual):
                saida.append(float(atual))
        elif isinstance(atual, str):
            saida.extend(numeros_em(atual))
        elif isinstance(atual, dict):
            pilha.extend(atual.values())
        elif isinstance(atual, list | tuple | set):
            pilha.extend(atual)
    return saida


def indice_da_fonte(fontes: list[float]) -> set[float]:
    """Os valores da fonte em todas as formas que uma resposta lhes pode dar."""
    formas: set[float] = set()
    for v in set(fontes):
        for e in _ESCALAS:
            escalado = v * 10**e
            if not math.isfinite(escalado) or abs(escalado) > 1e15:
                continue
            for casas in _CASAS:
                arredondado = round(escalado, casas)
                formas.add(round(arredondado, 6))
                formas.add(round(abs(arredondado), 6))
    return formas


# Marcadores de lista — "(2)", "2." ou "2)" no início de linha — são ordem, não
# quantidade. Sem isto o braço isolado, cuja única fonte é a pergunta, pagava
# os seus passos numerados como invenções que o sistema (com mais fontes onde
# um 2 aparece por acaso) quase nunca pagava: réguas diferentes.
# Também a meio da linha, "… 1) reduzir …; 4) investir …" (ADR 406): medido nas
# respostas em produção, sem isto o "4" contava como número sem fonte.
_ENUMERACAO = re.compile(
    r"\(\d{1,2}\)|(?m:^\s*(?:[-*•]\s*)?\d{1,2}[.)](?=\s))|(?<![\w.,(])\d{1,2}\)(?=\s)"
)


def _potencia_de_dez(x: float) -> bool:
    """1, 10, 100, 1000…: constantes de unidade ("× 100", "por 1000 habitantes"),
    não valores. Medido no smoke: um braço isolado que se ABSTEVE escreveu a
    fórmula da variação com "× 100" e contava como valor inventado."""
    return x >= 1 and float(x).is_integer() and math.log10(x).is_integer()


def _tokens_afirmados(resposta: str) -> list[list[float]]:
    """As leituras de cada token que conta como quantidade afirmada: sem
    enumerações, anos e potências de dez."""
    texto = _ENUMERACAO.sub(" ", resposta or "")
    saida = []
    for m in _TOKEN.finditer(texto):
        token = m.group(0)
        leituras = _leituras(token)
        if not leituras or any(parece_um_ano(x) for x in leituras):
            continue
        if any(_potencia_de_dez(x) for x in leituras) and not _potencia_como_valor(
            token, texto[m.end() : m.end() + 2]
        ):
            continue
        saida.append(leituras)
    return saida


_DECIMAIS_A_ZERO = re.compile(r"\d+[.,]0{1,2}")


def _potencia_como_valor(token: str, depois: str) -> bool:
    """Uma potência de dez escrita como VALOR, não como constante de unidade (ADR 443).

    Uso real: "access to electricity was 100.00%" contava zero números e a
    resposta saía "sem valores". Uma percentagem ("100%") e um número com casas a
    zero ("100.00") são medidas; "× 100" e "por 1.000 habitantes" (três casas: um
    separador de milhares) continuam de fora."""
    return depois.lstrip().startswith("%") or bool(_DECIMAIS_A_ZERO.fullmatch(token))


def quantos_numeros_afirmados(resposta: str) -> int:
    """Quantos números a resposta afirma, com a mesma exclusão do
    `valores_sem_fonte` (ADR 406: zero números não é uma resposta verificada)."""
    return len(_tokens_afirmados(resposta))


def valores_sem_fonte(resposta: str, fontes: list[float]) -> list[float]:
    """Os números da resposta que nenhuma forma da fonte explica.

    Um ano não conta (é uma morada, não uma quantidade), nem uma potência de dez
    (é uma constante de unidade). Um token com duas
    leituras tem fonte se UMA delas tiver. Devolve a primeira leitura de cada
    token sem fonte, por ordem."""
    indice = indice_da_fonte(fontes)
    return [
        leituras[0]
        for leituras in _tokens_afirmados(resposta)
        if not any(round(x, 6) in indice or round(abs(x), 6) in indice for x in leituras)
    ]


# --------------------------------------------------------------------------
# Contas entre números da própria resposta (ADR 443)
# --------------------------------------------------------------------------

_MAX_OPERANDOS = 24


def contas_entre_os_escritos(resposta: str, fontes: list[float]) -> list[float]:
    """Os resultados das contas simples entre os números da resposta que TÊM fonte.

    Uso real: "21.88 in 2000 and 18.75 in 2021, a decrease of 3.13" — a diferença
    feita de cabeça estava certa (21.8764 − 18.7507 = 3.1257) e saía como "número
    sem fonte". Os operandos são os números escritos com fonte e os valores da
    fonte que eles arredondam; as contas são a diferença, a soma, os dois rácios e
    as duas variações percentuais. Determinística: o número passa a ter fonte
    porque se calcula a partir dela, não porque alguém o aceita."""
    indice = indice_da_fonte(fontes)
    escritos = [
        (x, casas)
        for x, casas, _ in numeros_com_casas(resposta)
        if not parece_um_ano(x) and (round(x, 6) in indice or round(abs(x), 6) in indice)
    ]
    operandos = {x for x, _ in escritos}
    for f in set(fontes):
        # Só o valor da fonte que, arredondado às casas escritas, É o número escrito.
        if any(round(f, casas) == round(x, casas) for x, casas in escritos):
            operandos.add(f)
    if len(operandos) > _MAX_OPERANDOS or len(operandos) < 2:
        return []
    contas: list[float] = []
    lista = sorted(operandos)
    for i, a in enumerate(lista):
        for b in lista[i + 1 :]:
            contas += [a - b, b - a, a + b]
            if b:
                contas += [a / b, (a - b) / b * 100]
            if a:
                contas += [b / a, (b - a) / a * 100]
    return [c for c in contas if math.isfinite(c)]

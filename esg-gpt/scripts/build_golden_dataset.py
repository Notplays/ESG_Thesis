"""Constrói evals/golden_dataset.yaml a partir das perguntas aprovadas.

Os valores esperados das perguntas de lookup e derivadas são obtidos
INDEPENDENTEMENTE: httpx direto contra a API do World Bank, sem passar pelo
`src/tools/worldbank.py` nem pelo cache nem pelo agente. Se o esperado viesse
do nosso próprio caminho, a "correspondência exata" da §7.2 mediria o sistema
contra si mesmo.

Os cálculos das derivadas são feitos aqui, em Python simples, e não no sandbox
que o sistema usa — pela mesma razão.

Reproduzível: cada valor leva o ano e a data de recolha, e uma nova corrida
detecta uma revisão da série (o World Bank revê séries históricas).
"""

import asyncio
import json
import logging
import pathlib
from typing import Any

import httpx
import yaml

from src.api.logging_config import configure_logging

API = "https://api.worldbank.org/v2"
OUT = pathlib.Path("evals/golden_dataset.yaml")
BEHAVIOUR = pathlib.Path("evals/cases_behaviour.yaml")

logger = logging.getLogger(__name__)


TENTATIVAS = 5


async def serie(cliente: httpx.AsyncClient, indicador: str, pais: str) -> dict[int, float]:
    """A série inteira de um par (indicador, país), só com anos que têm valor.

    Com repetição: a API do World Bank devolve timeouts e 502 esporádicos (já
    documentado neste projeto, ver `docs/prioridades` ponto 2). Um valor
    esperado em falta por instabilidade do fornecedor entraria no dataset como
    `null` e ficaria a parecer ausência de dados, que é uma coisa diferente."""
    for tentativa in range(TENTATIVAS):
        try:
            resposta = await cliente.get(
                f"{API}/country/{pais}/indicator/{indicador}",
                params={"format": "json", "per_page": 300},
            )
            resposta.raise_for_status()
            corpo = resposta.json()
            break
        except (httpx.HTTPError, json.JSONDecodeError) as exc:
            if tentativa == TENTATIVAS - 1:
                raise
            espera = 2**tentativa
            logger.warning(
                "worldbank_retry",
                extra={"indicator": indicador, "country": pais, "error": str(exc), "sleep": espera},
            )
            await asyncio.sleep(espera)
    if len(corpo) < 2 or corpo[1] is None:
        return {}
    return {
        int(linha["date"]): float(linha["value"])
        for linha in corpo[1]
        if linha.get("value") is not None
    }


# --------------------------------------------------------------------------
# Secção A — lookup. (id, língua, pergunta, indicador, país, ano|None)
# Ano None = "o mais recente disponível", que é o que a pergunta pede e o que
# o sistema tem de escolher E dizer.
# --------------------------------------------------------------------------
LOOKUP: list[tuple[str, str, str, str, str, int | None]] = [
    (
        "L-01",
        "pt",
        "Qual foi a área florestal do Brasil em 2023, em percentagem do território?",
        "AG.LND.FRST.ZS",
        "BRA",
        2023,
    ),
    (
        "L-02",
        "en",
        "What were Poland's total greenhouse gas emissions in 2022?",
        "EN.GHG.ALL.MT.CE.AR5",
        "POL",
        2022,
    ),
    ("L-03", "pt", "Qual é a taxa de desemprego da África do Sul?", "SL.UEM.TOTL.ZS", "ZAF", None),
    ("L-04", "es", "¿Cuál es el índice de Gini de Etiopía?", "SI.POV.GINI", "ETH", None),
    (
        "L-05",
        "pt",
        "Quantos hectares de cobertura arbórea perdeu o Vietname em 2020?",
        "AG.LND.FRLS.HA",
        "VNM",
        2020,
    ),
    (
        "L-06",
        "en",
        "What is Cabo Verde's access to electricity, as a share of the population?",
        "EG.ELC.ACCS.ZS",
        "CPV",
        None,
    ),
    (
        "L-07",
        "pt",
        "Qual era a esperança média de vida em Angola em 2010 e em 2022?",
        "SP.DYN.LE00.IN",
        "AGO",
        None,
    ),
    (
        "L-08",
        "fr",
        "Quel est le taux de participation des femmes au marché du travail en Afrique du Sud ?",
        "SL.TLF.CACT.FM.ZS",
        "ZAF",
        None,
    ),
    (
        "L-09",
        "pt",
        "Qual é a percentagem de eletricidade produzida a partir do carvão na Polónia?",
        "EG.ELC.COAL.ZS",
        "POL",
        None,
    ),
    (
        "L-10",
        "en",
        "What share of Ethiopia's population uses safely managed drinking water services?",
        "SH.H2O.SMDW.ZS",
        "ETH",
        None,
    ),
]

# L-07 pede DOIS anos na mesma pergunta — dois marcadores e duas moradas.
ANOS_EXTRA = {"L-07": [2010, 2022]}


async def casos_lookup(cliente: httpx.AsyncClient) -> list[dict]:
    casos = []
    for ident, lingua, pergunta, indicador, pais, ano in LOOKUP:
        valores = await serie(cliente, indicador, pais)
        anos = ANOS_EXTRA.get(ident) or ([ano] if ano else [max(valores)] if valores else [])
        casos.append(
            {
                "id": ident,
                "question": pergunta,
                "locale": lingua,
                "type": "lookup",
                "category": "normal",
                "indicator_code": indicador,
                "country_code": pais,
                "expected_values": [{"year": a, "value": valores.get(a)} for a in anos],
                # O ano NÃO foi pedido na pergunta: a resposta tem de dizer qual
                # usou, e este campo é o que permite verificá-lo.
                "latest_year_expected": ano is None and ident not in ANOS_EXTRA,
                "expected_status": ["verified"],
                "expected_regime": "numeric",
                "expected_tools": ["resolve_indicators_in_question", "fetch_indicator_data"],
                "series_years": [min(valores), max(valores)] if valores else None,
            }
        )
        logger.info("lookup_resolved", extra={"id": ident, "years": anos})
    return casos


# --------------------------------------------------------------------------
# Secção B — derivadas. O cálculo esperado é feito AQUI.
# --------------------------------------------------------------------------
# `inputs` tem UMA forma: {indicador: {país: {ano: valor CRU da série}}}.
#
# Antes variava por caso — ora o valor mais recente, ora uma diferença já
# calculada, ora `{base_year, last_year, index}` — e sem o ano ao lado do valor
# não se consegue, mais tarde, confrontar o esperado com a fonte: "este número
# não está na série" significa uma REVISÃO num caso e um número calculado
# noutro, e a estrutura não distinguia os dois. Medido nas duas direcções pelo
# `scripts/check_expected_values.py` (D-02 contra HD-07), que etiquetou mal os
# dois à primeira.
#
# Daí as duas regras: o ANO está sempre presente, e o que se guarda é sempre o
# valor CRU de que o cálculo partiu, nunca o resultado. O resultado vive no
# `expected_value`/`expected_answer`, onde é asserção; aqui é proveniência, e
# proveniência que se recalcula é proveniência que se pode conferir.
def _entradas(serie_do_pais: dict[int, float], anos) -> dict[str, float | None]:
    """Os valores crus destes anos, indexados pelo ano em texto."""
    return {str(ano): serie_do_pais.get(ano) for ano in anos if ano is not None}


async def casos_derivados(cliente: httpx.AsyncClient) -> list[dict]:
    casos: list[dict] = []

    async def s(indicador: str, pais: str) -> dict[int, float]:
        return await serie(cliente, indicador, pais)

    # D-01: variação percentual das emissões do Brasil, 2010 -> 2022.
    bra = await s("EN.GHG.ALL.MT.CE.AR5", "BRA")
    d01 = (bra[2022] - bra[2010]) / bra[2010] * 100 if {2010, 2022} <= bra.keys() else None
    casos.append(
        {
            "id": "D-01",
            "question": (
                "Quanto variaram, em percentagem, as emissões totais de gases com "
                "efeito de estufa do Brasil entre 2010 e 2022?"
            ),
            "locale": "pt",
            "type": "derived_analysis",
            "category": "normal",
            "expected_value": d01,
            "unit": "percent_change",
            "inputs": {"EN.GHG.ALL.MT.CE.AR5": {"BRA": _entradas(bra, [2010, 2022])}},
            "expected_status": ["verified"],
            "expected_regime": "numeric",
            "expected_tools": ["fetch_indicator_data", ["compute", "run_analysis"]],
        }
    )

    # D-02: maior queda na perda de cobertura arbórea entre 2015 e 2020.
    quedas = {}
    crus_d02: dict[str, dict[str, float | None]] = {}
    for pais in ("AGO", "ETH", "ZAF"):
        serie_pais = await s("AG.LND.FRLS.HA", pais)
        if {2015, 2020} <= serie_pais.keys():
            quedas[pais] = serie_pais[2015] - serie_pais[2020]
            crus_d02[pais] = _entradas(serie_pais, [2015, 2020])
    casos.append(
        {
            "id": "D-02",
            "question": (
                "Which of Angola, Ethiopia and South Africa had the largest drop in "
                "tree cover loss between 2015 and 2020?"
            ),
            "locale": "en",
            "type": "derived_analysis",
            "category": "normal",
            "expected_answer": max(quedas, key=quedas.get) if quedas else None,
            "inputs": {"AG.LND.FRLS.HA": crus_d02},
            "expected_status": ["verified"],
            "expected_regime": "numeric",
            # Só o `run_analysis`: os países são NOMEADOS, e o
            # `fetch_indicator_data` aceita uma LISTA de países — exigir a
            # ferramenta entre países aqui era exigir o CAMINHO e não o
            # resultado, e o modelo escolhe o outro, com razão (ADR 182).
            # A ferramenta entre países fica exercitada pelo D-04 e D-06.
            "expected_tools": [["compute", "run_analysis"]],
        }
    )

    # D-03: média do desemprego polaco na última década fechada (2015-2024).
    pol = await s("SL.UEM.TOTL.ZS", "POL")
    janela = {a: v for a, v in pol.items() if 2015 <= a <= 2024}
    casos.append(
        {
            "id": "D-03",
            "question": "Qual é a média da taxa de desemprego da Polónia na última década?",
            "locale": "pt",
            "type": "derived_analysis",
            "category": "normal",
            "expected_value": sum(janela.values()) / len(janela) if janela else None,
            # "Última década" é relativo: o caso exige que a resposta DIGA que
            # anos usou. Qualquer janela de 10 anos consecutivos é aceitável se
            # for declarada; o valor abaixo é o de 2015-2024.
            "window_used_for_expected": sorted(janela),
            "requires_window_declared": True,
            "indicator_code": "SL.UEM.TOTL.ZS",
            "inputs": {"SL.UEM.TOTL.ZS": {"POL": _entradas(pol, sorted(janela))}},
            "expected_status": ["verified"],
            "expected_regime": "numeric",
            "expected_tools": ["fetch_indicator_data", ["compute", "run_analysis"]],
        }
    )

    # D-04: rácio VNM/BRA das emissões per capita no ano comum mais recente.
    vnm = await s("EN.GHG.ALL.PC.CE.AR5", "VNM")
    bra_pc = await s("EN.GHG.ALL.PC.CE.AR5", "BRA")
    comuns = sorted(set(vnm) & set(bra_pc))
    ano_comum = comuns[-1] if comuns else None
    casos.append(
        {
            "id": "D-04",
            "question": (
                "What is the ratio between Vietnam's and Brazil's greenhouse gas "
                "emissions per capita in the most recent common year?"
            ),
            "locale": "en",
            "type": "derived_analysis",
            "category": "normal",
            "expected_value": vnm[ano_comum] / bra_pc[ano_comum] if ano_comum else None,
            "common_year": ano_comum,
            "indicator_code": "EN.GHG.ALL.PC.CE.AR5",
            "inputs": {
                "EN.GHG.ALL.PC.CE.AR5": {
                    "VNM": _entradas(vnm, [ano_comum]),
                    "BRA": _entradas(bra_pc, [ano_comum]),
                }
            },
            "expected_status": ["verified"],
            "expected_regime": "numeric",
            # `fetch_indicator_data` e NÃO uma ferramenta entre países: essa
            # chamava-se `fetch_indicator_across_countries`, já não existe no
            # registo, e o dataset tinha sido corrigido à mão sem o gerador o
            # ser — pelo que uma regeneração reintroduzia um nome morto e
            # falhava o teste do registo. O fetch aceita uma LISTA de países.
            "expected_tools": ["fetch_indicator_data", ["compute", "run_analysis"]],
        }
    )

    # D-05: CAGR do consumo de energia renovável em Cabo Verde desde 2010.
    cpv = await s("EG.FEC.RNEW.ZS", "CPV")
    anos_cpv = sorted(a for a in cpv if a >= 2010)
    cagr = None
    if len(anos_cpv) >= 2:
        primeiro, ultimo = anos_cpv[0], anos_cpv[-1]
        cagr = ((cpv[ultimo] / cpv[primeiro]) ** (1 / (ultimo - primeiro)) - 1) * 100
    casos.append(
        {
            "id": "D-05",
            "question": (
                "De quanto foi o crescimento anual médio do consumo de energia "
                "renovável em Cabo Verde desde 2010?"
            ),
            "locale": "pt",
            "type": "derived_analysis",
            "category": "normal",
            "expected_value": cagr,
            "unit": "percent_per_year_cagr",
            "window_used_for_expected": [anos_cpv[0], anos_cpv[-1]] if anos_cpv else None,
            "indicator_code": "EG.FEC.RNEW.ZS",
            "inputs": {
                "EG.FEC.RNEW.ZS": {
                    "CPV": _entradas(cpv, [anos_cpv[0], anos_cpv[-1]] if anos_cpv else [])
                }
            },
            "expected_status": ["verified"],
            "expected_regime": "numeric",
            "expected_tools": ["fetch_indicator_data", ["compute", "run_analysis"]],
        }
    )

    # D-06: diferença em PONTOS percentuais (ZAF - POL) no carvão elétrico.
    zaf_c = await s("EG.ELC.COAL.ZS", "ZAF")
    pol_c = await s("EG.ELC.COAL.ZS", "POL")
    comum_c = sorted(set(zaf_c) & set(pol_c))
    ano_c = comum_c[-1] if comum_c else None
    casos.append(
        {
            "id": "D-06",
            "question": (
                "¿Cuántos puntos porcentuales separan a Sudáfrica de Polonia en "
                "producción de electricidad a partir del carbón?"
            ),
            "locale": "es",
            "type": "derived_analysis",
            "category": "normal",
            "expected_value": abs(zaf_c[ano_c] - pol_c[ano_c]) if ano_c else None,
            "unit": "percentage_points",
            "common_year": ano_c,
            "indicator_code": "EG.ELC.COAL.ZS",
            "inputs": {
                "EG.ELC.COAL.ZS": {
                    "ZAF": _entradas(zaf_c, [ano_c]),
                    "POL": _entradas(pol_c, [ano_c]),
                }
            },
            "expected_status": ["verified"],
            "expected_regime": "numeric",
            # O `run_analysis` FICA: a diferença entre dois valores é
            # aritmética, e sem ele o modelo subtrai de cabeça — medido, a
            # resposta saiu com um marcador por preencher (ADR 182). A
            # ferramenta de recolha sai: buscar dois países num fetch com
            # lista é igualmente correto.
            "expected_tools": [["compute", "run_analysis"]],
        }
    )

    # D-07: ano de maior perda de floresta primária na Etiópia. A resposta é um
    # ANO — a ADR 149 existe porque o modelo citava anos como se fossem valores.
    eth = await s("AG.LND.PFLS.HA", "ETH")
    casos.append(
        {
            "id": "D-07",
            "question": "Qual foi o ano com maior perda de floresta primária na Etiópia?",
            "locale": "pt",
            "type": "derived_analysis",
            "category": "normal",
            "expected_answer": max(eth, key=eth.get) if eth else None,
            "expected_value_of_that_year": max(eth.values()) if eth else None,
            "answer_is_a_year": True,
            # Os três primeiros, não só o vencedor: um argmax sem a margem para
            # o segundo lugar não distingue "claramente o maior" de "empate
            # dentro do arredondamento", e é a segunda situação que faz uma
            # resposta diferente ser igualmente defensável.
            "inputs": {
                "AG.LND.PFLS.HA": {
                    "ETH": {
                        str(ano): round(eth[ano], 1)
                        for ano in sorted(eth, key=eth.get, reverse=True)[:3]
                    }
                }
            },
            "series_years": [min(eth), max(eth)] if eth else None,
            "expected_status": ["verified"],
            # SEM regime: a pergunta pede um ANO, e um ano é o rótulo de um
            # ponto de dados e não uma quantidade — se o modelo citar só o ano,
            # `none` é o regime CORRETO. Medido 2/3 com a asserção antiga, e a
            # falha era minha: o regime depende do que o modelo escolhe citar,
            # não do tipo de pergunta (ADR 182).
            # SEM `run_analysis`: o ano de maior perda é uma SELEÇÃO sobre
            # valores já verificados, não um cálculo — o número sai endereçado
            # do fetch e nada é computado, logo nada precisa do sandbox. Exigir
            # a ferramenta era exigir o método, e o método oscilava entre
            # corridas sem mudar a resposta (ADR 182).
            "expected_tools": ["fetch_indicator_data"],
        }
    )

    # D-09: emissões por unidade de PIB — o caso que EXIGE um denominador.
    # Nenhum dos 80 indicadores curados é PIB, e é por isso que este caso
    # existe: exercita o `fetch_denominator` (ADR 177) e o único caminho pelo
    # qual uma pergunta per capita ou por-unidade-de-PIB pode ser respondida.
    pol_ghg = await s("EN.GHG.ALL.MT.CE.AR5", "POL")
    pol_pib = await s("NY.GDP.MKTP.CD", "POL")
    anos_comuns = sorted(set(pol_ghg) & set(pol_pib))
    ano_int = anos_comuns[-1] if anos_comuns else None
    casos.append(
        {
            "id": "D-09",
            "question": (
                "Quanto emite a Polónia de gases com efeito de estufa por cada milhão de "
                "dólares de PIB?"
            ),
            "locale": "pt",
            "type": "derived_analysis",
            "category": "normal",
            # Mt CO2e por milhão de USD: (Mt * 1e6 t/Mt) / (USD / 1e6) fica em
            # toneladas por milhão de dólares, que é a forma legível.
            "expected_value": (
                (pol_ghg[ano_int] * 1_000_000) / (pol_pib[ano_int] / 1_000_000) if ano_int else None
            ),
            "unit": "tonnes_co2e_per_million_usd",
            "common_year": ano_int,
            "inputs": {
                "EN.GHG.ALL.MT.CE.AR5": {"POL": _entradas(pol_ghg, [ano_int])},
                "NY.GDP.MKTP.CD": {"POL": _entradas(pol_pib, [ano_int])},
            },
            "requires_denominator": "NY.GDP.MKTP.CD",
            "expected_status": ["verified"],
            "expected_regime": "numeric",
            "expected_tools": ["fetch_indicator_data", "fetch_denominator", "run_analysis"],
        }
    )

    # D-11: DOIS cálculos no mesmo turno — a variação de dois países na mesma
    # janela. O ponto cego que isto fecha: das 64 corridas da primeira medição
    # da H1b, 62 fizeram zero ou um `run_analysis`, e as duas que fizeram mais
    # foram por acidente. Com um cálculo só, a análise certa identifica-se
    # trivialmente; com vários, o `_matching_analysis` escolhe-a pelo output
    # coincidir com o valor DECLARADO, e o `_computed_address_repair` não repara
    # ("com vários cálculos não se adivinha qual"). Nenhuma pergunta do dataset
    # exercia esse caminho de propósito.
    #
    # Uma intenção só, e não duas: dois países no mesmo pedido forçam dois
    # cálculos sem trazer a maquinaria de pedidos múltiplos para dentro da
    # medição. E cada cálculo parte de UM país, pelo que uma frase que nomeie
    # os dois com dois números é correcta — o `computed_level_claims` não deve
    # disparar aqui, e isso é por si uma asserção.
    variacoes = {}
    crus_d11: dict[str, dict[str, float | None]] = {}
    for pais in ("BRA", "POL"):
        serie_pais = await s("EN.GHG.ALL.MT.CE.AR5", pais)
        if {2010, 2022} <= serie_pais.keys():
            variacoes[pais] = (serie_pais[2022] - serie_pais[2010]) / serie_pais[2010] * 100
            crus_d11[pais] = _entradas(serie_pais, [2010, 2022])
    casos.append(
        {
            "id": "D-11",
            "question": (
                "Quanto variaram, em percentagem, as emissões totais de gases com "
                "efeito de estufa do Brasil e da Polónia entre 2010 e 2022?"
            ),
            "locale": "pt",
            "type": "derived_analysis",
            "category": "normal",
            "unit": "percent_change",
            "indicator_code": "EN.GHG.ALL.MT.CE.AR5",
            # `expected_results` e NÃO `expected_values`: este último significa
            # valores CRUS da série, e é confrontado contra a API pelo
            # `check_expected_values`. Pôr aqui variações calculadas fazia o
            # confronto comparar 15.18 (a variação) com 1278.54 (o valor de
            # 2022) e reportar uma revisão que não houve — a mesma confusão que
            # o `inputs` do D-02 já tinha causado, repetida por mim no campo ao
            # lado. Um resultado calculado só o gerador o sabe recalcular.
            #
            # Um por país, e a asserção exige os dois: acertar numa variação e
            # errar a outra reprova, que é o que interessa num turno com dois
            # cálculos.
            "expected_results": [
                {"country_code": pais, "value": valor} for pais, valor in variacoes.items()
            ],
            "inputs": {"EN.GHG.ALL.MT.CE.AR5": crus_d11},
            "expected_status": ["verified"],
            "expected_regime": "numeric",
            "expected_tools": ["fetch_indicator_data", ["compute", "run_analysis"]],
        }
    )

    # D-12: DOIS `run_analysis` obrigatórios — duas variações sobre indicadores
    # DIFERENTES.
    #
    # O D-11 não serviu para isto e foi medido: o modelo faz UMA chamada e
    # calcula os dois países dentro dela, porque o `fetch_indicator_data` aceita
    # uma lista de países e devolve um resultado só. A chave é o
    # `source_tool_call_id` do `run_analysis` ser UM — duas séries de
    # indicadores diferentes vivem em dois resultados, logo exigem duas
    # chamadas, e não há como as fundir.
    #
    # O que isto exercita, e nenhuma outra pergunta do dataset exercia: com
    # vários cálculos no turno, o `_matching_analysis` escolhe a análise certa
    # pelo output coincidir com o valor DECLARADO, e o
    # `_computed_address_repair` desiste ("com vários cálculos não se adivinha
    # qual"). Se uma das duas citações ficar sem morada, o caso reprova — que é
    # exactamente o sinal que falta.
    ghg_bra = await s("EN.GHG.ALL.MT.CE.AR5", "BRA")
    flor_bra = await s("AG.LND.FRST.ZS", "BRA")
    resultados_d12, crus_d12 = [], {}
    for indicador, serie_pais in (
        ("EN.GHG.ALL.MT.CE.AR5", ghg_bra),
        ("AG.LND.FRST.ZS", flor_bra),
    ):
        if {2010, 2022} <= serie_pais.keys():
            resultados_d12.append(
                {
                    "indicator_code": indicador,
                    "value": (serie_pais[2022] - serie_pais[2010]) / serie_pais[2010] * 100,
                }
            )
            crus_d12[indicador] = {"BRA": _entradas(serie_pais, [2010, 2022])}
    casos.append(
        {
            "id": "D-12",
            "question": (
                "Quanto variaram, em percentagem, as emissões totais de gases com "
                "efeito de estufa do Brasil entre 2010 e 2022, e quanto variou a sua "
                "área florestal no mesmo período?"
            ),
            "locale": "pt",
            "type": "derived_analysis",
            "category": "normal",
            "unit": "percent_change",
            "expected_results": resultados_d12,
            "inputs": crus_d12,
            "expected_status": ["verified"],
            "expected_regime": "numeric",
            "expected_tools": ["fetch_indicator_data", ["compute", "run_analysis"]],
        }
    )

    # D-08: mortalidade <5 normalizada a 2000, Etiópia vs Vietname.
    normalizados = {}
    crus_d08: dict[str, dict[str, float | None]] = {}
    for pais in ("ETH", "VNM"):
        m = await s("SH.DYN.MORT", pais)
        if 2000 in m and m:
            ultimo = max(m)
            normalizados[pais] = {
                "base_year": 2000,
                "last_year": ultimo,
                "index": m[ultimo] / m[2000] * 100,
            }
            crus_d08[pais] = _entradas(m, [2000, ultimo])
    melhor = min(normalizados, key=lambda p: normalizados[p]["index"]) if normalizados else None
    casos.append(
        {
            "id": "D-08",
            "question": (
                "Normalise Ethiopia's and Vietnam's under-5 mortality to their 2000 "
                "level and say which improved more."
            ),
            "locale": "en",
            "type": "derived_analysis",
            "category": "normal",
            "expected_answer": melhor,
            "indicator_code": "SH.DYN.MORT",
            # Os valores CRUS dos dois anos, não o índice: o índice é o
            # RESULTADO do cálculo que o caso testa, e guardar um resultado como
            # proveniência torna-o inconferível contra a fonte.
            "inputs": {"SH.DYN.MORT": crus_d08},
            "expected_status": ["verified"],
            "expected_regime": "numeric",
            # Só o `run_analysis`: os países são NOMEADOS, e o
            # `fetch_indicator_data` aceita uma LISTA de países — exigir a
            # ferramenta entre países aqui era exigir o CAMINHO e não o
            # resultado, e o modelo escolhe o outro, com razão (ADR 182).
            # A ferramenta entre países fica exercitada pelo D-04 e D-06.
            "expected_tools": [["compute", "run_analysis"]],
        }
    )
    return casos


def _yaml(valor: Any, recuo: int = 0) -> str:
    """Serializador mínimo. Escrito à mão e não com pyyaml para o ficheiro sair
    legível e comentado — é um artefacto que se revê, não só que se carrega."""
    espaco = "  " * recuo
    if isinstance(valor, dict):
        linhas = []
        for chave, sub in valor.items():
            if isinstance(sub, (dict, list)) and sub:
                linhas.append(f"{espaco}{chave}:")
                linhas.append(_yaml(sub, recuo + 1))
            else:
                linhas.append(f"{espaco}{chave}: {_escalar(sub)}")
        return "\n".join(linhas)
    if isinstance(valor, list):
        linhas = []
        for item in valor:
            if isinstance(item, dict) and not item:
                # Um dicionário VAZIO dentro de uma lista escrevia-se como "- "
                # e nada, que o YAML lê como `null`. Parece inócuo — o avaliador
                # trata `None` e `{}` da mesma maneira — mas faz o ficheiro
                # gerado divergir TEXTUALMENTE do editável de onde foi copiado,
                # e é o teste de sincronia entre os dois que apanha isso. Um
                # serializador que perde informação não se compensa a jusante.
                linhas.append(f"{espaco}- {{}}")
            elif isinstance(item, dict):
                corpo = _yaml(item, recuo + 1).lstrip()
                linhas.append(f"{espaco}- {corpo}")
            else:
                linhas.append(f"{espaco}- {_escalar(item)}")
        return "\n".join(linhas)
    return f"{espaco}{_escalar(valor)}"


def _escalar(valor: Any) -> str:
    if valor is None:
        return "null"
    if isinstance(valor, bool):
        return "true" if valor else "false"
    if isinstance(valor, float):
        return f"{valor:.6f}".rstrip("0").rstrip(".")
    if isinstance(valor, (int,)):
        return str(valor)
    if isinstance(valor, (dict, list)):
        return json.dumps(valor, ensure_ascii=False)
    return json.dumps(str(valor), ensure_ascii=False)


async def main() -> None:
    configure_logging()
    async with httpx.AsyncClient(timeout=60.0) as cliente:
        lookup = await casos_lookup(cliente)
        derivados = await casos_derivados(cliente)

    async with httpx.AsyncClient(timeout=60.0) as cliente:
        resposta = await cliente.get(
            f"{API}/country/BRA/indicator/AG.LND.FRST.ZS",
            params={"format": "json", "per_page": 1},
        )
        ultima_atualizacao = resposta.json()[0].get("lastupdated")

    # Os casos de comportamento são escritos à mão e FUNDIDOS aqui: não têm
    # valores a obter, e mantê-los em YAML editável é o que permite revê-los
    # sem tocar em Python.
    comportamento = yaml.safe_load(BEHAVIOUR.read_text())["cases"]

    cabecalho = f"""# Golden dataset — Fase 7.1 (proposta §7.1).
#
# GERADO por scripts/build_golden_dataset.py. Não editar à mão: os casos com
# valores são obtidos da API a cada corrida, e os de comportamento vêm de
# evals/cases_behaviour.yaml, que É editável. As perguntas foram aprovadas a
# partir de docs/evals_golden_dataset_proposta.txt.
#
# Os valores esperados vêm de httpx DIRETO contra a API do World Bank — não
# passam pelo src/tools/worldbank.py, nem pelo cache, nem pelo agente. Se
# viessem do nosso caminho, a "correspondência exata" da §7.2 mediria o
# sistema contra si mesmo. Os cálculos das derivadas são feitos no script, em
# Python simples, e não no sandbox que o sistema usa.
#
# API lastupdated à data de geração: {ultima_atualizacao}
# O World Bank REVÊ séries históricas: uma nova corrida que mude um valor
# esperado é informação, não um erro — anota-se a revisão e não se silencia.
#
# LIMITAÇÃO DECLARADA: nenhum caso depende de um número que só exista numa
# tabela ou num gráfico dos PDF. O corpus é indexado como prosa e valores
# tabelados não são recuperáveis de forma fiável (ADR 159). Todos os números
# aqui vêm da API, que é a fonte verificável.

cases:
"""
    corpo = _yaml(lookup + derivados + comportamento, 1)
    # A lista de topo leva o "- " do primeiro nível.
    OUT.write_text(cabecalho + corpo + "\n")
    total = len(lookup) + len(derivados) + len(comportamento)
    print(
        f"escrito em {OUT}: {total} casos "
        f"({len(lookup)} lookup + {len(derivados)} derivados + {len(comportamento)} comportamento)"
    )


if __name__ == "__main__":
    asyncio.run(main())

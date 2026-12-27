# ruff: noqa: E501
"""Gera o conjunto RETIDO 3: 20 derivadas para testar o R4 (ADR 452) em dados não vistos.

As perguntas foram escritas por um subagente sem contexto do sistema, a partir só das
20 formas derivadas do retido 2 e da lista de pares já usados
(`evals/retido3_perguntas.md`, aprovadas pelo David a 2026-12-24).

As regras de cálculo são as de `build_retido2_dataset.py`, sem mudanças: valores de
httpx DIRETO contra a API (nunca `src/tools/worldbank.py`) e contas em Python simples.
"""

import asyncio
import importlib.util
import pathlib
import sys

import httpx

RAIZ = pathlib.Path(__file__).resolve().parent
OUT = pathlib.Path("evals/retido3_dataset.yaml")


def _importar(nome: str):
    spec = importlib.util.spec_from_file_location(nome, RAIZ / f"{nome}.py")
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[nome] = modulo
    spec.loader.exec_module(modulo)
    return modulo


_R2 = _importar("build_retido2_dataset")
_G, _entradas = _R2._G, _R2._entradas
_ano_comum, _variacao, _cagr, _CALCULO = _R2._ano_comum, _R2._variacao, _R2._cagr, _R2._CALCULO

VARIACAO = [
    (
        "HD3-01",
        "pt",
        "Quanto variou, em percentagem, a população do Paquistão entre 2014 e 2024?",
        "SP.POP.TOTL",
        "PAK",
        2014,
        2024,
    ),
    (
        "HD3-02",
        "en",
        "By what percentage did access to electricity in Uganda change between 2010 and 2020?",
        "EG.ELC.ACCS.ZS",
        "UGA",
        2010,
        2020,
    ),
    (
        "HD3-03",
        "es",
        "¿Cuánto variaron, en porcentaje, las emisiones de metano de México entre 2012 y 2022?",
        "EN.GHG.CH4.MT.CE.AR5",
        "MEX",
        2012,
        2022,
    ),
]
MEDIA = [
    (
        "HD3-04",
        "pt",
        "Qual é a média da taxa de desemprego da África do Sul na última década?",
        "SL.UEM.TOTL.ZS",
        "ZAF",
    ),
    (
        "HD3-05",
        "en",
        "What is India's average PM2.5 exposure over the last decade?",
        "EN.ATM.PM25.MC.M3",
        "IND",
    ),
]
RAZAO = [
    (
        "HD3-06",
        "en",
        "What is the ratio between Australia's and Canada's greenhouse gas emissions per capita in the most recent common year?",
        "EN.GHG.ALL.PC.CE.AR5",
        "AUS",
        "CAN",
    ),
    (
        "HD3-07",
        "pt",
        "Qual é a razão entre o consumo de energia per capita de Espanha e de Itália?",
        "EG.USE.PCAP.KG.OE",
        "ESP",
        "ITA",
    ),
]
CAGR = [
    (
        "HD3-08",
        "pt",
        "De quanto foi o crescimento anual médio da eletricidade renovável na Alemanha desde 2010?",
        "EG.ELC.RNEW.ZS",
        "DEU",
        2010,
    ),
    (
        "HD3-09",
        "en",
        "What has been the average annual growth in scientific journal articles in Indonesia since 2010?",
        "IP.JRN.ARTC.SC",
        "IDN",
        2010,
    ),
]
PONTOS = [
    (
        "HD3-10",
        "en",
        "How many percentage points separate Ecuador from Bolivia in forest area?",
        "AG.LND.FRST.ZS",
        "ECU",
        "BOL",
    ),
    (
        "HD3-11",
        "pt",
        "Quantos pontos percentuais separam o Gana da Nigéria no acesso a combustíveis limpos para cozinhar?",
        "EG.CFT.ACCS.ZS",
        "GHA",
        "NGA",
    ),
    (
        "HD3-12",
        "es",
        "¿Cuántos puntos porcentuales separan a Ecuador de Uruguay en participación en la fuerza laboral?",
        "SL.TLF.ACTI.ZS",
        "ECU",
        "URY",
    ),
]
EXTREMO = [
    (
        "HD3-13",
        "pt",
        "Qual foi o ano com maior perda de cobertura arbórea na Bolívia?",
        "AG.LND.FRLS.HA",
        "BOL",
        "max",
    ),
    (
        "HD3-14",
        "en",
        "In which year was Spain's unemployment rate lowest?",
        "SL.UEM.TOTL.ZS",
        "ESP",
        "min",
    ),
    (
        "HD3-20",
        "es",
        "¿En qué año fue mayor la producción de electricidad a partir de carbón en Colombia?",
        "EG.ELC.COAL.ZS",
        "COL",
        "max",
    ),
]
NORMALIZACAO = [
    (
        "HD3-15",
        "pt",
        "Quanto metano emite o Uruguai por habitante?",
        "EN.GHG.CH4.MT.CE.AR5",
        "SP.POP.TOTL",
        "URY",
        1_000_000,
        "tonnes_co2e_per_person",
    ),
    (
        "HD3-16",
        "en",
        "How much CO2 does South Africa emit per million dollars of GDP?",
        "EN.GHG.CO2.MT.CE.AR5",
        "NY.GDP.MKTP.CD",
        "ZAF",
        1_000_000,
        "tonnes_co2_per_million_usd",
    ),
    (
        "HD3-17",
        "pt",
        "Quanto óxido nitroso emite a Irlanda por habitante?",
        "EN.GHG.N2O.MT.CE.AR5",
        "SP.POP.TOTL",
        "IRL",
        1_000_000,
        "tonnes_co2e_per_person",
    ),
    (
        "HD3-18",
        "en",
        "What are Thailand's greenhouse gas emissions per member of the labour force?",
        "EN.GHG.ALL.MT.CE.AR5",
        "SL.TLF.TOTL.IN",
        "THA",
        1_000_000,
        "tonnes_co2e_per_worker",
    ),
]
SELECAO = (
    "HD3-19",
    "pt",
    "Entre a Jordânia, o Iraque, a Arábia Saudita e Omã, qual tem a taxa de fertilidade mais alta?",
    "SP.DYN.TFRT.IN",
    ("JOR", "IRQ", "SAU", "OMN"),
)


async def casos(cliente: httpx.AsyncClient) -> list[dict]:  # noqa: C901
    saida: list[dict] = []

    async def s(indicador: str, pais: str) -> dict[int, float]:
        return await _G.serie(cliente, indicador, pais)

    def guardar(**campos) -> None:
        saida.append(
            {
                "locale": campos.pop("locale"),
                "type": "derived_analysis",
                "category": "normal",
                "expected_status": ["verified"],
                "expected_regime": "numeric",
                **campos,
            }
        )

    for ident, lingua, pergunta, ind, pais, de, para in VARIACAO:
        sp = await s(ind, pais)
        guardar(
            id=ident,
            locale=lingua,
            question=pergunta,
            expected_value=_variacao(sp, de, para),
            unit="percent_change",
            inputs={ind: {pais: {str(de): sp.get(de), str(para): sp.get(para)}}},
            expected_tools=["fetch_indicator_data", _CALCULO],
        )
    for ident, lingua, pergunta, ind, pais in MEDIA:
        sp = await s(ind, pais)
        fim = max(sp) if sp else 0
        janela = {a: v for a, v in sp.items() if fim - 9 <= a <= fim}
        guardar(
            id=ident,
            locale=lingua,
            question=pergunta,
            expected_value=sum(janela.values()) / len(janela) if janela else None,
            window_used_for_expected=sorted(janela),
            requires_window_declared=True,
            indicator_code=ind,
            inputs={ind: {pais: _entradas(sp, sorted(janela))}},
            expected_tools=["fetch_indicator_data", _CALCULO],
        )
    for ident, lingua, pergunta, ind, a, b in RAZAO:
        sa, sb = await s(ind, a), await s(ind, b)
        ano = _ano_comum(sa, sb)
        guardar(
            id=ident,
            locale=lingua,
            question=pergunta,
            expected_value=sa[ano] / sb[ano] if ano and sb.get(ano) else None,
            common_year=ano,
            indicator_code=ind,
            inputs={ind: {a: _entradas(sa, [ano]), b: _entradas(sb, [ano])}},
            expected_tools=["fetch_indicator_data", _CALCULO],
        )
    for ident, lingua, pergunta, ind, pais, desde in CAGR:
        sp = await s(ind, pais)
        taxa, janela = _cagr(sp, desde)
        guardar(
            id=ident,
            locale=lingua,
            question=pergunta,
            expected_value=taxa,
            unit="percent_per_year_cagr",
            window_used_for_expected=janela or None,
            indicator_code=ind,
            inputs={ind: {pais: _entradas(sp, janela or [])}},
            expected_tools=["fetch_indicator_data", _CALCULO],
        )
    for ident, lingua, pergunta, ind, a, b in PONTOS:
        sa, sb = await s(ind, a), await s(ind, b)
        ano = _ano_comum(sa, sb)
        guardar(
            id=ident,
            locale=lingua,
            question=pergunta,
            expected_value=abs(sa[ano] - sb[ano]) if ano else None,
            unit="percentage_points",
            common_year=ano,
            indicator_code=ind,
            inputs={ind: {a: _entradas(sa, [ano]), b: _entradas(sb, [ano])}},
            expected_tools=["fetch_indicator_data", _CALCULO],
        )
    for ident, lingua, pergunta, ind, pais, qual in EXTREMO:
        sp = await s(ind, pais)
        escolha = (max if qual == "max" else min)(sp, key=sp.get) if sp else None
        guardar(
            id=ident,
            locale=lingua,
            question=pergunta,
            expected_answer=escolha,
            answer_is_a_year=True,
            expected_value_of_that_year=sp.get(escolha) if escolha else None,
            series_years=[min(sp), max(sp)] if sp else None,
            indicator_code=ind,
            inputs={ind: {pais: _entradas(sp, [escolha])}},
            expected_tools=["fetch_indicator_data"],
        )
    for ident, lingua, pergunta, ind, divisor, pais, escala, unidade in NORMALIZACAO:
        suj, apoio = await s(ind, pais), await s(divisor, pais)
        ano = _ano_comum(suj, apoio)
        guardar(
            id=ident,
            locale=lingua,
            question=pergunta,
            expected_value=(suj[ano] * escala / (apoio[ano] / escala))
            if ano and apoio.get(ano)
            else None,
            unit=unidade,
            common_year=ano,
            inputs={ind: {pais: _entradas(suj, [ano])}, divisor: {pais: _entradas(apoio, [ano])}},
            requires_denominator=divisor,
            expected_tools=["fetch_indicator_data", "fetch_denominator", _CALCULO],
        )
    ident, lingua, pergunta, ind, paises = SELECAO
    maiores, crus = {}, {}
    for pais in paises:
        sp = await s(ind, pais)
        ano = max(sp) if sp else None
        if ano:
            maiores[pais], crus[pais] = sp[ano], _entradas(sp, [ano])
    guardar(
        id=ident,
        locale=lingua,
        question=pergunta,
        expected_answer=max(maiores, key=maiores.get) if maiores else None,
        indicator_code=ind,
        inputs={ind: crus},
        expected_tools=["fetch_indicator_data"],
    )
    return sorted(saida, key=lambda c: c["id"])


async def main() -> None:
    async with httpx.AsyncClient(timeout=60.0) as cliente:
        derivados = await casos(cliente)
    cabecalho = """# Conjunto RETIDO 3 (2026-12-24): 20 derivadas, para testar o R4 (ADR 452).
#
# GERADO por scripts/thesis/build_retido3_dataset.py. Perguntas escritas por um subagente
# sem contexto do sistema (evals/retido3_perguntas.md), aprovadas pelo David.
#
# REGRA DE USO: CORRE UMA VEZ E NADA É CORRIGIDO COM BASE NELE.

cases:
"""
    OUT.write_text(cabecalho + _G._yaml(derivados, 1) + "\n")
    faltam = [
        c["id"]
        for c in derivados
        if c.get("expected_value") is None and c.get("expected_answer") is None
    ]
    print(f"escrito em {OUT}: {len(derivados)} casos; sem valor: {faltam or 'nenhum'}")


if __name__ == "__main__":
    asyncio.run(main())

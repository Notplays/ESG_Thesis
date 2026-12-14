"""Gera o conjunto RETIDO 2 (ADR 367): a metade numérica contra a API do World
Bank, mais a de comportamento de `evals/retido2_behaviour.yaml`.

Porque existe: o retido 1 correu uma vez (ADR 365), as suas falhas foram depois
corrigidas (ADR 366), e deixou de estar retido. Este estima o sistema corrigido.

Regras, as mesmas do retido 1 e fixadas antes de qualquer corrida
(`docs/evals_retido2_proposta.md`):
  - cada caso espelha a FORMA de um do retido 1 (HL-07 -> HL2-07), com outro par
    (indicador, país); nenhum par daqui aparece no desenvolvimento (golden,
    derived_extra, retido 1) — `test_golden_dataset` verifica-o;
  - os valores esperados vêm de httpx DIRETO contra a API, nunca pelo
    `src/tools/worldbank.py`, e as contas fazem-se aqui em Python simples;
  - as asserções seguem as regras do desenvolvimento em vigor: o RESULTADO e não
    o caminho (ADR 182, 264, 366).
"""

import asyncio
import importlib.util
import logging
import pathlib
import sys

import httpx
import yaml

from src.api.logging_config import configure_logging

RAIZ = pathlib.Path(__file__).resolve().parent
OUT = pathlib.Path("evals/retido2_dataset.yaml")
COMPORTAMENTO = pathlib.Path("evals/retido2_behaviour.yaml")

logger = logging.getLogger(__name__)


def _importar(nome: str):
    """Por caminho de ficheiro porque `scripts/` não é um pacote."""
    spec = importlib.util.spec_from_file_location(nome, RAIZ / f"{nome}.py")
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[nome] = modulo
    spec.loader.exec_module(modulo)
    return modulo


_R1 = _importar("build_retido1_dataset")
_G = _R1._G
_entradas = _G._entradas
_ano_comum, _variacao, _cagr = _R1._ano_comum, _R1._variacao, _R1._cagr

# Os cálculos derivados aceitam qualquer das duas ferramentas (ADR 264).
_CALCULO = ["compute", "run_analysis"]

# --------------------------------------------------------------------------
# Secção A — consultas simples. 20 pares (indicador, país) novos.
# (id, língua, pergunta, indicador, país, ano ou None para "o mais recente")
# --------------------------------------------------------------------------
LOOKUP: list[tuple[str, str, str, str, str, int | None]] = [
    (
        "HL2-01",
        "pt",
        "Que percentagem da população da Colômbia usava água potável gerida de forma "
        "segura em 2020?",
        "SH.H2O.SMDW.ZS",
        "COL",
        2020,
    ),
    (
        "HL2-02",
        "en",
        "What share of Ghana's GDP comes from agriculture, forestry and fishing?",
        "NV.AGR.TOTL.ZS",
        "GHA",
        None,
    ),
    (
        "HL2-03",
        "es",
        "¿Cuál es la tasa de alfabetización de adultos en Marruecos?",
        "SE.ADT.LITR.ZS",
        "MAR",
        None,
    ),
    (
        "HL2-04",
        "fr",
        "Quelle est l'espérance de vie à la naissance au Sénégal ?",
        "SP.DYN.LE00.IN",
        "SEN",
        None,
    ),
    (
        "HL2-05",
        "pt",
        "Qual é a taxa de fertilidade em Moçambique?",
        "SP.DYN.TFRT.IN",
        "MOZ",
        None,
    ),
    (
        "HL2-06",
        "en",
        "What were Argentina's methane emissions in 2019?",
        "EN.GHG.CH4.MT.CE.AR5",
        "ARG",
        2019,
    ),
    (
        "HL2-07",
        "pt",
        "Que percentagem do território da Tailândia é área protegida?",
        "ER.PTD.TOTL.ZS",
        "THA",
        None,
    ),
    (
        "HL2-08",
        "en",
        "How much does South Korea spend on research and development as a share of GDP?",
        "GB.XPD.RSDV.GD.ZS",
        "KOR",
        None,
    ),
    (
        "HL2-09",
        "es",
        "¿Cuál es la densidad de población de Colombia?",
        "EN.POP.DNST",
        "COL",
        None,
    ),
    (
        "HL2-10",
        "pt",
        "Qual era a taxa de desemprego da Turquia em 2021?",
        "SL.UEM.TOTL.ZS",
        "TUR",
        2021,
    ),
    (
        "HL2-11",
        "en",
        "What is the prevalence of undernourishment in Bangladesh?",
        "SN.ITK.DEFC.ZS",
        "BGD",
        None,
    ),
    (
        "HL2-12",
        "fr",
        "Quelle part de l'électricité du Maroc est produite à partir du charbon ?",
        "EG.ELC.COAL.ZS",
        "MAR",
        None,
    ),
    (
        "HL2-13",
        "pt",
        "Que percentagem da população do Japão tem 65 anos ou mais?",
        "SP.POP.65UP.TO.ZS",
        "JPN",
        None,
    ),
    (
        "HL2-14",
        "en",
        "What was Vietnam's control of corruption estimate in 2022?",
        "GOV_WGI_CC.EST",
        "VNM",
        2022,
    ),
    (
        "HL2-15",
        "pt",
        "Quantas camas de hospital por mil habitantes tem a Roménia?",
        "SH.MED.BEDS.ZS",
        "ROU",
        None,
    ),
    (
        "HL2-16",
        "es",
        "¿Qué porcentaje de la población rural de Perú tiene acceso a electricidad?",
        "EG.ELC.ACCS.RU.ZS",
        "PER",
        None,
    ),
    (
        "HL2-17",
        "en",
        "What was Nepal's net migration in 2020?",
        "SM.POP.NETM",
        "NPL",
        2020,
    ),
    (
        "HL2-18",
        "pt",
        "Qual é o nível de stress hídrico do Egito?",
        "ER.H2O.FWST.ZS",
        "EGY",
        None,
    ),
    (
        "HL2-19",
        "en",
        "What share of Australia's energy consumption comes from fossil fuels?",
        "EG.USE.COMM.FO.ZS",
        "AUS",
        None,
    ),
    (
        "HL2-20",
        "fr",
        "Quel est le taux d'achèvement du primaire au Niger ?",
        "SE.PRM.CMPT.ZS",
        "NER",
        None,
    ),
]


async def casos_lookup(cliente: httpx.AsyncClient) -> list[dict]:
    casos = []
    for ident, lingua, pergunta, indicador, pais, ano in LOOKUP:
        valores = await _G.serie(cliente, indicador, pais)
        anos = [ano] if ano else ([max(valores)] if valores else [])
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
                "latest_year_expected": ano is None,
                "expected_status": ["verified"],
                "expected_regime": "numeric",
                "expected_tools": ["resolve_indicators_in_question", "fetch_indicator_data"],
                "series_years": [min(valores), max(valores)] if valores else None,
            }
        )
        logger.info("retido2_lookup", extra={"id": ident, "years": anos})
    return casos


async def casos_derivados(cliente: httpx.AsyncClient) -> list[dict]:  # noqa: C901
    casos: list[dict] = []

    async def s(indicador: str, pais: str) -> dict[int, float]:
        return await _G.serie(cliente, indicador, pais)

    def guardar(**campos) -> None:
        casos.append(
            {
                "locale": campos.pop("locale"),
                "type": "derived_analysis",
                "category": "normal",
                "expected_status": ["verified"],
                "expected_regime": "numeric",
                **campos,
            }
        )

    # --- variação percentual numa janela explícita (espelha HD-01..03) -------
    for ident, lingua, pergunta, indicador, pais, de, para in (
        (
            "HD2-01",
            "pt",
            "Quanto variou, em percentagem, a população da Etiópia entre 2014 e 2024?",
            "SP.POP.TOTL",
            "ETH",
            2014,
            2024,
        ),
        (
            "HD2-02",
            "en",
            "By what percentage did access to electricity in Nigeria change between 2010 and 2020?",
            "EG.ELC.ACCS.ZS",
            "NGA",
            2010,
            2020,
        ),
        (
            "HD2-03",
            "es",
            "¿Cuánto variaron, en porcentaje, las emisiones de metano de Brasil entre 2012 y 2022?",
            "EN.GHG.CH4.MT.CE.AR5",
            "BRA",
            2012,
            2022,
        ),
    ):
        serie_pais = await s(indicador, pais)
        guardar(
            id=ident,
            locale=lingua,
            question=pergunta,
            expected_value=_variacao(serie_pais, de, para),
            unit="percent_change",
            inputs={
                indicador: {pais: {str(de): serie_pais.get(de), str(para): serie_pais.get(para)}}
            },
            expected_tools=["fetch_indicator_data", _CALCULO],
        )

    # --- média da última década (espelha HD-04/05) ---------------------------
    # A janela são os dez anos que acabam no último com valor: o caso aceita
    # qualquer janela de dez anos desde que a resposta a declare.
    for ident, lingua, pergunta, indicador, pais in (
        (
            "HD2-04",
            "pt",
            "Qual é a média da taxa de desemprego da Colômbia na última década?",
            "SL.UEM.TOTL.ZS",
            "COL",
        ),
        (
            "HD2-05",
            "en",
            "What is Egypt's average PM2.5 exposure over the last decade?",
            "EN.ATM.PM25.MC.M3",
            "EGY",
        ),
    ):
        serie_pais = await s(indicador, pais)
        fim = max(serie_pais) if serie_pais else 0
        janela = {a: v for a, v in serie_pais.items() if fim - 9 <= a <= fim}
        guardar(
            id=ident,
            locale=lingua,
            question=pergunta,
            expected_value=sum(janela.values()) / len(janela) if janela else None,
            window_used_for_expected=sorted(janela),
            requires_window_declared=True,
            indicator_code=indicador,
            inputs={indicador: {pais: _entradas(serie_pais, sorted(janela))}},
            expected_tools=["fetch_indicator_data", _CALCULO],
        )

    # --- razão entre dois países (espelha HD-06/07) --------------------------
    for ident, lingua, pergunta, indicador, a_pais, b_pais in (
        (
            "HD2-06",
            "en",
            "What is the ratio between Chile's and Argentina's greenhouse gas emissions "
            "per capita in the most recent common year?",
            "EN.GHG.ALL.PC.CE.AR5",
            "CHL",
            "ARG",
        ),
        (
            "HD2-07",
            "pt",
            "Qual é a razão entre o consumo de energia per capita da Polónia e de Portugal?",
            "EG.USE.PCAP.KG.OE",
            "POL",
            "PRT",
        ),
    ):
        sa, sb = await s(indicador, a_pais), await s(indicador, b_pais)
        ano = _ano_comum(sa, sb)
        guardar(
            id=ident,
            locale=lingua,
            question=pergunta,
            expected_value=sa[ano] / sb[ano] if ano and sb.get(ano) else None,
            common_year=ano,
            indicator_code=indicador,
            inputs={indicador: {a_pais: _entradas(sa, [ano]), b_pais: _entradas(sb, [ano])}},
            expected_tools=["fetch_indicator_data", _CALCULO],
        )

    # --- crescimento anual composto (espelha HD-08/09) -----------------------
    for ident, lingua, pergunta, indicador, pais, desde in (
        (
            "HD2-08",
            "pt",
            "De quanto foi o crescimento anual médio da eletricidade renovável no Quénia "
            "desde 2010?",
            "EG.ELC.RNEW.ZS",
            "KEN",
            2010,
        ),
        (
            "HD2-09",
            "en",
            "What has been the average annual growth in scientific journal articles in "
            "Vietnam since 2010?",
            "IP.JRN.ARTC.SC",
            "VNM",
            2010,
        ),
    ):
        serie_pais = await s(indicador, pais)
        taxa, janela = _cagr(serie_pais, desde)
        guardar(
            id=ident,
            locale=lingua,
            question=pergunta,
            expected_value=taxa,
            unit="percent_per_year_cagr",
            window_used_for_expected=janela or None,
            indicator_code=indicador,
            inputs={indicador: {pais: _entradas(serie_pais, janela or [])}},
            expected_tools=["fetch_indicator_data", _CALCULO],
        )

    # --- distância em pontos percentuais (espelha HD-10..12) -----------------
    for ident, lingua, pergunta, indicador, a_pais, b_pais in (
        (
            "HD2-10",
            "en",
            "How many percentage points separate Colombia from Peru in forest area?",
            "AG.LND.FRST.ZS",
            "COL",
            "PER",
        ),
        (
            "HD2-11",
            "pt",
            "Quantos pontos percentuais separam o Quénia da Tanzânia no acesso a "
            "combustíveis limpos para cozinhar?",
            "EG.CFT.ACCS.ZS",
            "KEN",
            "TZA",
        ),
        (
            "HD2-12",
            "es",
            "¿Cuántos puntos porcentuales separan a Bolivia de Paraguay en participación "
            "en la fuerza laboral?",
            "SL.TLF.ACTI.ZS",
            "BOL",
            "PRY",
        ),
    ):
        sa, sb = await s(indicador, a_pais), await s(indicador, b_pais)
        ano = _ano_comum(sa, sb)
        guardar(
            id=ident,
            locale=lingua,
            question=pergunta,
            expected_value=abs(sa[ano] - sb[ano]) if ano else None,
            unit="percentage_points",
            common_year=ano,
            indicator_code=indicador,
            inputs={indicador: {a_pais: _entradas(sa, [ano]), b_pais: _entradas(sb, [ano])}},
            expected_tools=["fetch_indicator_data", _CALCULO],
        )

    # --- o ano do extremo (espelha HD-13/14): uma SELEÇÃO, não um cálculo ----
    for ident, lingua, pergunta, indicador, pais, qual in (
        (
            "HD2-13",
            "pt",
            "Qual foi o ano com maior perda de cobertura arbórea no Peru?",
            "AG.LND.FRLS.HA",
            "PER",
            "max",
        ),
        (
            "HD2-14",
            "en",
            "In which year was Argentina's unemployment rate lowest?",
            "SL.UEM.TOTL.ZS",
            "ARG",
            "min",
        ),
    ):
        serie_pais = await s(indicador, pais)
        escolha = (
            (max if qual == "max" else min)(serie_pais, key=serie_pais.get) if serie_pais else None
        )
        guardar(
            id=ident,
            locale=lingua,
            question=pergunta,
            expected_answer=escolha,
            answer_is_a_year=True,
            expected_value_of_that_year=serie_pais.get(escolha) if escolha else None,
            series_years=[min(serie_pais), max(serie_pais)] if serie_pais else None,
            indicator_code=indicador,
            inputs={indicador: {pais: _entradas(serie_pais, [escolha])}},
            expected_tools=["fetch_indicator_data"],
        )

    # --- normalização por uma série de apoio (espelha HD-15..18) -------------
    # Só quocientes que o catálogo NÃO publica: um publicado (a densidade, as
    # emissões per capita) responde-se com um fetch e não testa o denominador
    # (HD-17, ADR 366).
    for ident, lingua, pergunta, indicador, divisor, pais, escala, unidade in (
        (
            "HD2-15",
            "pt",
            "Quanto metano emite a Argentina por habitante?",
            "EN.GHG.CH4.MT.CE.AR5",
            "SP.POP.TOTL",
            "ARG",
            1_000_000,
            "tonnes_co2e_per_person",
        ),
        (
            "HD2-16",
            "en",
            "How much CO2 does Türkiye emit per million dollars of GDP?",
            "EN.GHG.CO2.MT.CE.AR5",
            "NY.GDP.MKTP.CD",
            "TUR",
            1_000_000,
            "tonnes_co2_per_million_usd",
        ),
        (
            "HD2-17",
            "pt",
            "Quanto óxido nitroso emite a Nova Zelândia por habitante?",
            "EN.GHG.N2O.MT.CE.AR5",
            "SP.POP.TOTL",
            "NZL",
            1_000_000,
            "tonnes_co2e_per_person",
        ),
        (
            "HD2-18",
            "en",
            "What are Kenya's greenhouse gas emissions per member of the labour force?",
            "EN.GHG.ALL.MT.CE.AR5",
            "SL.TLF.TOTL.IN",
            "KEN",
            1_000_000,
            "tonnes_co2e_per_worker",
        ),
    ):
        sujeito, apoio = await s(indicador, pais), await s(divisor, pais)
        ano = _ano_comum(sujeito, apoio)
        guardar(
            id=ident,
            locale=lingua,
            question=pergunta,
            # A mesma fórmula do retido 1: a escala é a conversão legível, e o
            # avaliador aceita uma potência de dez como a mesma quantidade (ADR 185).
            expected_value=(
                (
                    sujeito[ano] * escala / (apoio[ano] / escala)
                    if escala > 1
                    else sujeito[ano] / apoio[ano]
                )
                if ano and apoio.get(ano)
                else None
            ),
            unit=unidade,
            common_year=ano,
            inputs={
                indicador: {pais: _entradas(sujeito, [ano])},
                divisor: {pais: _entradas(apoio, [ano])},
            },
            requires_denominator=divisor,
            expected_tools=["fetch_indicator_data", "fetch_denominator", _CALCULO],
        )

    # --- o extremo ENTRE países (espelha HD-19): uma seleção -----------------
    maiores: dict[str, float] = {}
    crus: dict[str, dict[str, float | None]] = {}
    for pais in ("TUN", "DZA", "MAR", "EGY"):
        serie_pais = await s("SP.DYN.TFRT.IN", pais)
        ano = max(serie_pais) if serie_pais else None
        if ano:
            maiores[pais] = serie_pais[ano]
            crus[pais] = _entradas(serie_pais, [ano])
    guardar(
        id="HD2-19",
        locale="pt",
        question=(
            "Entre a Tunísia, a Argélia, Marrocos e o Egito, qual tem a taxa de fertilidade "
            "mais alta?"
        ),
        expected_answer=max(maiores, key=maiores.get) if maiores else None,
        indicator_code="SP.DYN.TFRT.IN",
        inputs={"SP.DYN.TFRT.IN": crus},
        expected_tools=["fetch_indicator_data"],
    )

    # --- o ano do extremo, segunda forma (espelha HD-20) ---------------------
    chl = await s("EG.ELC.COAL.ZS", "CHL")
    ano_max = max(chl, key=chl.get) if chl else None
    guardar(
        id="HD2-20",
        locale="es",
        question="¿En qué año fue mayor la producción de electricidad a partir de carbón en Chile?",
        expected_answer=ano_max,
        answer_is_a_year=True,
        expected_value_of_that_year=chl.get(ano_max) if ano_max else None,
        series_years=[min(chl), max(chl)] if chl else None,
        indicator_code="EG.ELC.COAL.ZS",
        inputs={"EG.ELC.COAL.ZS": {"CHL": _entradas(chl, [ano_max])}},
        expected_tools=["fetch_indicator_data"],
    )

    return casos


async def main() -> None:
    configure_logging()
    async with httpx.AsyncClient(timeout=60.0) as cliente:
        lookups = await casos_lookup(cliente)
        derivados = await casos_derivados(cliente)
    comportamento = yaml.safe_load(COMPORTAMENTO.read_text())["cases"]

    cabecalho = """# Conjunto RETIDO 2 (ADR 367).
#
# GERADO por scripts/thesis/build_retido2_dataset.py: a metade numérica é obtida da API;
# a de comportamento vem de evals/retido2_behaviour.yaml.
#
# REGRA DE USO, e é a única coisa que torna este conjunto retido:
#     CORRE UMA VEZ, NO FIM, E NADA É CORRIGIDO COM BASE NELE.
#
# Nenhum par (indicador, país) daqui aparece no desenvolvimento (golden,
# derived_extra, retido 1). Os valores esperados vêm de httpx DIRETO contra a
# API, e os cálculos das derivadas são feitos no script, em Python simples.

cases:
"""
    corpo = _G._yaml(lookups + derivados + comportamento, 1)
    OUT.write_text(cabecalho + corpo + "\n")
    print(
        f"escrito em {OUT}: {len(lookups) + len(derivados) + len(comportamento)} casos "
        f"({len(lookups)} lookup + {len(derivados)} derivados + "
        f"{len(comportamento)} comportamento)"
    )


if __name__ == "__main__":
    asyncio.run(main())

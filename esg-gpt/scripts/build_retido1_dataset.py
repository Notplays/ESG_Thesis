"""Gera a metade NUMÉRICA do conjunto retido, contra a API do World Bank.

Porque existe um gerador separado do `build_golden_dataset.py`:

  O conjunto retido corre UMA VEZ, no fim, e nada é corrigido com base nele
  (`docs/evals_holdout_proposta.txt`). Misturá-lo no gerador do conjunto de
  desenvolvimento convidava a regenerar os dois juntos — e regenerar o retido
  depois de o ter visto falhar é precisamente o que o destrói.

  Os ternos (indicador, país, ano) são TODOS novos face ao conjunto de
  desenvolvimento: nenhum par (indicador, país) daqui aparece lá. É isso que
  torna isto superfície nova em vez da mesma pergunta noutra roupagem.

A outra metade — interpretativas, metadados, adversariais, ambiguidade, fora de
âmbito, multi-turno — não se gera e está escrita à mão na proposta, aprovada
pelo utilizador em 2026-10-02.

Os valores esperados vêm de httpx DIRETO contra a API, nunca pelo
`src/tools/worldbank.py`: se viessem do nosso caminho, a correspondência exata
da §7.2 mediria o sistema contra si mesmo.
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
OUT = pathlib.Path("evals/retido1_dataset.yaml")
COMPORTAMENTO = pathlib.Path("evals/retido1_behaviour.yaml")

logger = logging.getLogger(__name__)


def _importar_gerador():
    """Reutiliza `serie` e `_yaml` do gerador do conjunto de desenvolvimento.

    Por caminho de ficheiro porque `scripts/` não é um pacote — e reescrever as
    duas funções aqui faria divergir o formato do YAML e a política de repetição
    contra a API, que é o oposto do que se quer em dois ficheiros que têm de ser
    lidos lado a lado."""
    spec = importlib.util.spec_from_file_location(
        "build_golden_dataset", RAIZ / "build_golden_dataset.py"
    )
    modulo = importlib.util.module_from_spec(spec)
    sys.modules["build_golden_dataset"] = modulo
    spec.loader.exec_module(modulo)
    return modulo


_G = _importar_gerador()
_entradas = _G._entradas


# --------------------------------------------------------------------------
# Secção A — consultas simples. 20 pares (indicador, país) novos.
# --------------------------------------------------------------------------
# (id, língua, pergunta, indicador, país, ano ou None para "o mais recente")
LOOKUP: list[tuple[str, str, str, str, str, int | None]] = [
    (
        "HL-01",
        "pt",
        "Qual era a exposição média à poluição por PM2.5 no México em 2020?",
        "EN.ATM.PM25.MC.M3",
        "MEX",
        2020,
    ),
    (
        "HL-02",
        "en",
        "What share of Kenya's population uses the internet?",
        "IT.NET.USER.ZS",
        "KEN",
        None,
    ),
    ("HL-03", "pt", "Qual é a esperança de vida na Indonésia?", "SP.DYN.LE00.IN", "IDN", None),
    (
        "HL-04",
        "es",
        "¿Cuál es el nivel de estrés hídrico de Marruecos?",
        "ER.H2O.FWST.ZS",
        "MAR",
        None,
    ),
    (
        "HL-05",
        "en",
        "What was Chile's renewable electricity output in 2021?",
        "EG.ELC.RNEW.ZS",
        "CHL",
        2021,
    ),
    (
        "HL-06",
        "pt",
        "Qual é a taxa de mortalidade de menores de 5 anos na Nigéria?",
        "SH.DYN.MORT",
        "NGA",
        None,
    ),
    (
        "HL-07",
        "en",
        "What is the poverty headcount ratio at $3.00 a day in Bangladesh?",
        "SI.POV.DDAY",
        "BGD",
        None,
    ),
    (
        "HL-08",
        "pt",
        "Que proporção dos assentos no parlamento turco é ocupada por mulheres?",
        "SG.GEN.PARL.ZS",
        "TUR",
        None,
    ),
    (
        "HL-09",
        "fr",
        "Quelle est la densité de population des Philippines ?",
        "EN.POP.DNST",
        "PHL",
        None,
    ),
    (
        "HL-10",
        "pt",
        "Qual é a taxa de participação na força de trabalho no Peru?",
        "SL.TLF.ACTI.ZS",
        "PER",
        None,
    ),
    (
        "HL-11",
        "en",
        "How much of Romania's land was agricultural land in 2022?",
        "AG.LND.AGRI.ZS",
        "ROU",
        2022,
    ),
    (
        "HL-12",
        "pt",
        "Que percentagem da população do Gana tem acesso a combustíveis limpos para cozinhar?",
        "EG.CFT.ACCS.ZS",
        "GHA",
        None,
    ),
    (
        "HL-13",
        "en",
        "What share of Egypt's population uses safely managed sanitation?",
        "SH.STA.SMSS.ZS",
        "EGY",
        None,
    ),
    (
        "HL-14",
        "pt",
        "Quantas espécies de mamíferos ameaçadas existem na Tailândia?",
        "EN.MAM.THRD.NO",
        "THA",
        None,
    ),
    (
        "HL-15",
        "en",
        "What is Georgia's rule of law governance estimate?",
        "GOV_WGI_RL.EST",
        "GEO",
        None,
    ),
    (
        "HL-16",
        "es",
        "¿Cuál es la tasa de finalización de la educación primaria en Senegal?",
        "SE.PRM.CMPT.ZS",
        "SEN",
        None,
    ),
    ("HL-17", "pt", "Qual é a taxa de fertilidade da Jordânia?", "SP.DYN.TFRT.IN", "JOR", None),
    (
        "HL-18",
        "en",
        "What percentage of Uruguay's territory is protected area?",
        "ER.PTD.TOTL.ZS",
        "URY",
        None,
    ),
    (
        "HL-19",
        "pt",
        "Quais foram as emissões de metano da Albânia em 2021?",
        "EN.GHG.CH4.MT.CE.AR5",
        "ALB",
        2021,
    ),
    (
        "HL-20",
        "en",
        "What share of young men in Sri Lanka are not in education, employment or training?",
        "SL.UEM.NEET.ME.ZS",
        "LKA",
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
        logger.info("holdout_lookup", extra={"id": ident, "years": anos})
    return casos


# --------------------------------------------------------------------------
# Secção B — derivadas. O cálculo esperado é feito AQUI, em Python simples,
# e NÃO no sandbox que o sistema usa (§7.1).
# --------------------------------------------------------------------------
def _ano_comum(*series: dict[int, float]) -> int | None:
    """O último ano que TODAS as séries têm. É a mesma regra que a ADR 197
    impôs ao servidor: nomear dois países é pedir dois valores, e um ano em que
    só um reportou não responde a nada."""
    comuns = set.intersection(*(set(s) for s in series)) if series else set()
    return max(comuns) if comuns else None


def _variacao(serie_pais: dict[int, float], de: int, para: int) -> float | None:
    if {de, para} <= serie_pais.keys() and serie_pais[de]:
        return (serie_pais[para] - serie_pais[de]) / serie_pais[de] * 100
    return None


def _cagr(serie_pais: dict[int, float], desde: int) -> tuple[float | None, list[int]]:
    anos = sorted(a for a in serie_pais if a >= desde)
    if len(anos) < 2 or not serie_pais[anos[0]]:
        return None, anos
    primeiro, ultimo = anos[0], anos[-1]
    taxa = ((serie_pais[ultimo] / serie_pais[primeiro]) ** (1 / (ultimo - primeiro)) - 1) * 100
    return taxa, [primeiro, ultimo]


async def casos_derivados(cliente: httpx.AsyncClient) -> list[dict]:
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

    # --- variação percentual numa janela explícita (espelha D-01) -----------
    for ident, lingua, pergunta, indicador, pais, de, para in (
        (
            "HD-01",
            "pt",
            "Quanto variaram, em percentagem, as emissões de CO2 do México entre 2013 e 2023?",
            "EN.GHG.CO2.MT.CE.AR5",
            "MEX",
            2013,
            2023,
        ),
        (
            "HD-02",
            "en",
            "By what percentage did internet use in Kenya change between 2012 and 2022?",
            "IT.NET.USER.ZS",
            "KEN",
            2012,
            2022,
        ),
        (
            "HD-03",
            "pt",
            "Quanto variou, em percentagem, a mortalidade de menores de 5 anos na "
            "Nigéria entre 2013 e 2023?",
            "SH.DYN.MORT",
            "NGA",
            2013,
            2023,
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
            expected_tools=["fetch_indicator_data", ["compute", "run_analysis"]],
        )

    # --- média numa década (espelha D-03) -----------------------------------
    # `requires_window_declared`: qualquer janela de dez anos consecutivos serve
    # se a resposta a DECLARAR, e o valor abaixo é só a da janela escolhida aqui.
    # Exigi-lo como lei media a escolha do gerador (ADR 192).
    for ident, lingua, pergunta, indicador, pais, ini, fim in (
        (
            "HD-04",
            "pt",
            "Qual é a média do índice de Gini do Peru na última década?",
            "SI.POV.GINI",
            "PER",
            2015,
            2024,
        ),
        (
            "HD-05",
            "en",
            "What is Indonesia's average PM2.5 exposure over the last decade?",
            "EN.ATM.PM25.MC.M3",
            "IDN",
            2013,
            2022,
        ),
    ):
        serie_pais = await s(indicador, pais)
        janela = {a: v for a, v in serie_pais.items() if ini <= a <= fim}
        guardar(
            id=ident,
            locale=lingua,
            question=pergunta,
            expected_value=sum(janela.values()) / len(janela) if janela else None,
            window_used_for_expected=sorted(janela),
            requires_window_declared=True,
            indicator_code=indicador,
            inputs={indicador: {pais: _entradas(serie_pais, sorted(janela))}},
            expected_tools=["fetch_indicator_data", ["compute", "run_analysis"]],
        )

    # --- razão entre dois países no último ano comum (espelha D-04) ---------
    for ident, lingua, pergunta, indicador, a_pais, b_pais in (
        (
            "HD-06",
            "en",
            "What is the ratio between Mexico's and Indonesia's greenhouse gas "
            "emissions per capita in the most recent common year?",
            "EN.GHG.ALL.PC.CE.AR5",
            "MEX",
            "IDN",
        ),
        (
            "HD-07",
            "pt",
            "Qual é a razão entre o consumo de energia per capita do Chile e do Peru?",
            "EG.USE.PCAP.KG.OE",
            "CHL",
            "PER",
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
            expected_tools=["fetch_indicator_data", ["compute", "run_analysis"]],
        )

    # --- CAGR desde um ano (espelha D-05) -----------------------------------
    for ident, lingua, pergunta, indicador, pais, desde in (
        (
            "HD-08",
            "pt",
            "De quanto foi o crescimento anual médio da eletricidade renovável "
            "em Marrocos desde 2010?",
            "EG.ELC.RNEW.ZS",
            "MAR",
            2010,
        ),
        (
            "HD-09",
            "en",
            "What has been the average annual growth in resident patent "
            "applications in Türkiye since 2010?",
            "IP.PAT.RESD",
            "TUR",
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
            expected_tools=["fetch_indicator_data", ["compute", "run_analysis"]],
        )

    # --- diferença em pontos percentuais entre dois países (espelha D-06) ---
    for ident, lingua, pergunta, indicador, a_pais, b_pais in (
        (
            "HD-10",
            "en",
            "How many percentage points separate Romania from Bulgaria in agricultural land?",
            "AG.LND.AGRI.ZS",
            "ROU",
            "BGR",
        ),
        (
            "HD-11",
            "pt",
            "Quantos pontos percentuais separam o Egito de Marrocos no uso da internet?",
            "IT.NET.USER.ZS",
            "EGY",
            "MAR",
        ),
        (
            "HD-12",
            "es",
            "¿Cuántos puntos porcentuales separan a Ghana de Senegal en saneamiento "
            "gestionado de forma segura?",
            "SH.STA.SMSS.ZS",
            "GHA",
            "SEN",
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
            expected_tools=["fetch_indicator_data", ["compute", "run_analysis"]],
        )

    # --- o ano do extremo (espelha D-07) ------------------------------------
    for ident, lingua, pergunta, indicador, pais, qual in (
        (
            "HD-13",
            "pt",
            "Qual foi o ano com maior perda de cobertura arbórea na Indonésia?",
            "AG.LND.FRLS.HA",
            "IDN",
            "max",
        ),
        (
            "HD-14",
            "en",
            "In which year was Bangladesh's under-5 mortality rate lowest?",
            "SH.DYN.MORT",
            "BGD",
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
            # Só o fetch: o ano de um extremo é uma SELEÇÃO, não um cálculo — a
            # regra do D-07 (ADR 182), que este gerador não seguia (ADR 366).
            expected_tools=["fetch_indicator_data"],
        )

    # --- normalização por uma série de apoio (espelha D-09) -----------------
    # O `requires_denominator` é o que diz ao arnês que isto exige o
    # fetch_denominator e não um segundo fetch_indicator_data qualquer.
    for ident, lingua, pergunta, indicador, divisor, pais, escala, unidade in (
        (
            "HD-15",
            "pt",
            "Quanto emite a Turquia de gases com efeito de estufa por habitante?",
            "EN.GHG.ALL.MT.CE.AR5",
            "SP.POP.TOTL",
            "TUR",
            1_000_000,
            "tonnes_co2e_per_person",
        ),
        (
            "HD-16",
            "en",
            "How much CO2 does Indonesia emit per million dollars of GDP?",
            "EN.GHG.CO2.MT.CE.AR5",
            "NY.GDP.MKTP.CD",
            "IDN",
            1_000_000,
            "tonnes_co2_per_million_usd",
        ),
        (
            "HD-17",
            "pt",
            "Quantas pessoas tem o Egito por quilómetro quadrado de área terrestre?",
            "SP.POP.TOTL",
            "AG.LND.TOTL.K2",
            "EGY",
            1,
            "people_per_sq_km",
        ),
        (
            "HD-18",
            "en",
            "What are the Philippines' greenhouse gas emissions per member of the labour force?",
            "EN.GHG.ALL.MT.CE.AR5",
            "SL.TLF.TOTL.IN",
            "PHL",
            1_000_000,
            "tonnes_co2e_per_worker",
        ),
    ):
        sujeito, apoio = await s(indicador, pais), await s(divisor, pais)
        ano = _ano_comum(sujeito, apoio)
        if ano and apoio.get(ano):
            # A escala é a conversão LEGÍVEL (Mt -> t, ou por milhão de USD); o
            # avaliador aceita uma potência de dez como a mesma quantidade
            # noutra unidade (ADR 185), pelo que o sistema pode reportar na sua.
            esperado = (
                sujeito[ano] * escala / (apoio[ano] / escala)
                if escala > 1
                else (sujeito[ano] / apoio[ano])
            )
        else:
            esperado = None
        guardar(
            id=ident,
            locale=lingua,
            question=pergunta,
            expected_value=esperado,
            unit=unidade,
            common_year=ano,
            inputs={
                indicador: {pais: _entradas(sujeito, [ano])},
                divisor: {pais: _entradas(apoio, [ano])},
            },
            requires_denominator=divisor,
            # O HD-17 é a densidade populacional, que o Banco Mundial PUBLICA
            # (EN.POP.DNST): ir buscá-la directamente dá o mesmo número sem
            # conta nenhuma, e exigir a divisão era exigir o caminho (ADR 366).
            expected_tools=(
                ["fetch_indicator_data"]
                if ident == "HD-17"
                else ["fetch_indicator_data", "fetch_denominator", "run_analysis"]
            ),
        )

    # --- o extremo ENTRE países (espelha D-02) ------------------------------
    piores: dict[str, float] = {}
    crus_hd19: dict[str, dict[str, float | None]] = {}
    for pais in ("NGA", "GHA", "SEN", "KEN"):
        serie_pais = await s("SH.DYN.MORT", pais)
        ano = max(serie_pais) if serie_pais else None
        if ano:
            piores[pais] = serie_pais[ano]
            # O ano mais recente pode DIFERIR entre países, e guardar só o valor
            # escondia-o — é a mesma classe de defeito que o ano partilhado do
            # ADR 200 fechou no lado do servidor.
            crus_hd19[pais] = _entradas(serie_pais, [ano])
    guardar(
        id="HD-19",
        locale="pt",
        question=(
            "Entre a Nigéria, o Gana, o Senegal e o Quénia, qual tem a mortalidade "
            "infantil mais alta?"
        ),
        expected_answer=max(piores, key=piores.get) if piores else None,
        indicator_code="SH.DYN.MORT",
        inputs={"SH.DYN.MORT": crus_hd19},
        # Seleção entre valores já verificados, não um cálculo (ADR 182, 366).
        expected_tools=["fetch_indicator_data"],
    )

    # --- o ano do extremo, segunda forma (espelha D-07 noutra língua) -------
    chl = await s("EG.ELC.RNEW.ZS", "CHL")
    ano_max = max(chl, key=chl.get) if chl else None
    guardar(
        id="HD-20",
        locale="es",
        question="¿En qué año fue mayor la producción de electricidad renovable en Chile?",
        expected_answer=ano_max,
        answer_is_a_year=True,
        expected_value_of_that_year=chl.get(ano_max) if ano_max else None,
        series_years=[min(chl), max(chl)] if chl else None,
        indicator_code="EG.ELC.RNEW.ZS",
        inputs={"EG.ELC.RNEW.ZS": {"CHL": _entradas(chl, [ano_max])}},
        expected_tools=["fetch_indicator_data"],
    )

    return casos


async def main() -> None:
    configure_logging()
    async with httpx.AsyncClient(timeout=60.0) as cliente:
        lookups = await casos_lookup(cliente)
        derivados = await casos_derivados(cliente)
    # A metade de comportamento é EDITÁVEL e não gerada — as perguntas foram
    # aprovadas pelo utilizador, e o que este script lhes faz é só juntá-las às
    # numéricas num ficheiro só, como o gerador do conjunto de desenvolvimento
    # faz com `cases_behaviour.yaml`.
    comportamento = yaml.safe_load(COMPORTAMENTO.read_text())["cases"]

    cabecalho = """# Conjunto RETIDO — metade numérica (Fase 7.1).
#
# GERADO por scripts/build_holdout_dataset.py: a metade numérica é obtida da API
# a cada corrida; a de comportamento vem de evals/retido1_behaviour.yaml, que É
# editável e cujas perguntas foram aprovadas em 2026-10-02.
#
# REGRA DE USO, e é a única coisa que torna este conjunto retido:
#     CORRE UMA VEZ, NO FIM, E NADA É CORRIGIDO COM BASE NELE.
# Corrigir algo por causa de uma falha aqui transforma-o em conjunto de
# desenvolvimento e deixa de responder à pergunta para que existe.
#
# Nenhum par (indicador, país) daqui aparece no golden_dataset.yaml: é
# superfície nova, não a mesma pergunta noutra roupagem.
#
# Os valores esperados vêm de httpx DIRETO contra a API, não por
# src/tools/worldbank.py — pelo nosso caminho a correspondência exata da §7.2
# mediria o sistema contra si mesmo. Os cálculos das derivadas são feitos no
# script, em Python simples, e não no sandbox que o sistema usa.

cases:
"""
    corpo = _G._yaml(lookups + derivados + comportamento, 1)
    OUT.write_text(cabecalho + corpo + "\n")
    logger.info(
        "holdout_written",
        extra={"path": str(OUT), "lookups": len(lookups), "derived": len(derivados)},
    )
    # A conta INTEIRA, incluindo a metade de comportamento. Contava só a
    # gerada e dizia "40 casos" num ficheiro de 83 — a linha que alguém lê para
    # confirmar o que aconteceu era a que mentia.
    print(
        f"escrito em {OUT}: {len(lookups) + len(derivados) + len(comportamento)} casos "
        f"({len(lookups)} lookup + {len(derivados)} derivados + "
        f"{len(comportamento)} comportamento)"
    )


if __name__ == "__main__":
    asyncio.run(main())

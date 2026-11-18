"""Constrói evals/derived_extra.yaml — 14 derivadas NOVAS contra o overfit.

Os 11 derivados do golden dataset foram corridos dezenas de vezes durante o
desenvolvimento, e várias correcções nasceram de um só caso (D-08, D-07). Um
sistema afinado contra onze perguntas pode estar a acertar AS ONZE e não a
classe. Estas catorze mudam indicador, país, língua, operação, eixo e janela, e
nenhuma foi vista pelo código antes de ser escrita.

Não substituem o holdout (83 casos, corre uma vez no fim): são um segundo
conjunto de DESENVOLVIMENTO, para medir generalização sem gastar o holdout.

Mesma regra do gerador principal: os valores esperados vêm de httpx DIRECTO
contra a API do World Bank, e as contas são feitas aqui em Python simples —
nunca pelo `src/tools/worldbank.py`, pelo cache, ou pela biblioteca de
operações do sistema.
"""

import asyncio
import datetime
import pathlib

import httpx

from scripts.build_golden_dataset import _entradas, _yaml, serie
from src.api.logging_config import configure_logging

OUT = pathlib.Path("evals/derived_extra.yaml")


def _pct(a: float, b: float) -> float:
    return (b - a) / a * 100


def _base(id_: str, question: str, locale: str, **campos) -> dict:
    return {
        "id": id_,
        "question": question,
        "locale": locale,
        "type": "derived_analysis",
        "category": "normal",
        **campos,
        "expected_status": ["verified"],
        # Sem regime quando a resposta É um ano, como o D-07: a única citação é
        # o ano, e um ano não é um número medido.
        **({} if campos.get("answer_is_a_year") else {"expected_regime": "numeric"}),
    }


async def casos(cliente: httpx.AsyncClient) -> list[dict]:
    async def s(indicador: str, pais: str) -> dict[int, float]:
        return await serie(cliente, indicador, pais)

    out: list[dict] = []
    este_ano = datetime.date.today().year

    # N-01 — variação percentual, um país, anos fixos (PT).
    moz = await s("EG.ELC.ACCS.ZS", "MOZ")
    out.append(
        _base(
            "N-01",
            "Quanto variou, em percentagem, o acesso à eletricidade em Moçambique "
            "entre 2010 e 2020?",
            "pt",
            expected_value=_pct(moz[2010], moz[2020]),
            indicator_code="EG.ELC.ACCS.ZS",
            inputs={"EG.ELC.ACCS.ZS": {"MOZ": _entradas(moz, [2010, 2020])}},
        )
    )

    # N-02 — diferença entre dois países no mesmo ano (EN).
    chl, bol = await s("SP.DYN.LE00.IN", "CHL"), await s("SP.DYN.LE00.IN", "BOL")
    out.append(
        _base(
            "N-02",
            "How many years higher was life expectancy at birth in Chile than in "
            "Bolivia in 2019?",
            "en",
            expected_value=chl[2019] - bol[2019],
            indicator_code="SP.DYN.LE00.IN",
            inputs={
                "SP.DYN.LE00.IN": {
                    "CHL": _entradas(chl, [2019]),
                    "BOL": _entradas(bol, [2019]),
                }
            },
        )
    )

    # N-03 — rácio entre dois países no mesmo ano (EN).
    deu, ind = await s("EG.USE.PCAP.KG.OE", "DEU"), await s("EG.USE.PCAP.KG.OE", "IND")
    out.append(
        _base(
            "N-03",
            "What is the ratio of Germany's energy use per capita to India's in 2014?",
            "en",
            expected_value=deu[2014] / ind[2014],
            indicator_code="EG.USE.PCAP.KG.OE",
            inputs={
                "EG.USE.PCAP.KG.OE": {
                    "DEU": _entradas(deu, [2014]),
                    "IND": _entradas(ind, [2014]),
                }
            },
        )
    )

    # N-04 — qual de três teve o maior aumento (PT). O vencedor tem de ser o
    # mesmo em pontos percentuais e em variação percentual: a pergunta não diz
    # qual, e um caso cuja resposta depende dessa leitura mede a leitura.
    parl = {p: await s("SG.GEN.PARL.ZS", p) for p in ("PRT", "ESP", "ITA")}
    pp = {p: v[2023] - v[2010] for p, v in parl.items()}
    pc = {p: _pct(v[2010], v[2023]) for p, v in parl.items()}
    assert max(pp, key=pp.get) == max(pc, key=pc.get), (pp, pc)
    out.append(
        _base(
            "N-04",
            "Qual destes países teve o maior aumento da proporção de mulheres no "
            "parlamento entre 2010 e 2023: Portugal, Espanha ou Itália?",
            "pt",
            expected_answer=max(pp, key=pp.get),
            indicator_code="SG.GEN.PARL.ZS",
            inputs={"SG.GEN.PARL.ZS": {p: _entradas(v, [2010, 2023]) for p, v in parl.items()}},
        )
    )

    # N-05 — CAGR, um país (EN). Em percentagem, como o D-05.
    ken = await s("IT.NET.USER.ZS", "KEN")
    out.append(
        _base(
            "N-05",
            "What was the compound annual growth rate of the share of individuals "
            "using the Internet in Kenya between 2012 and 2022?",
            "en",
            expected_value=((ken[2022] / ken[2012]) ** (1 / 10) - 1) * 100,
            indicator_code="IT.NET.USER.ZS",
            inputs={"IT.NET.USER.ZS": {"KEN": _entradas(ken, [2012, 2022])}},
        )
    )

    # N-06 — média numa janela fechada (PT).
    jpn = await s("SP.DYN.LE00.IN", "JPN")
    anos = range(2015, 2020)
    out.append(
        _base(
            "N-06",
            "Qual foi a média da esperança de vida à nascença no Japão entre 2015 e 2019?",
            "pt",
            expected_value=sum(jpn[a] for a in anos) / len(anos),
            indicator_code="SP.DYN.LE00.IN",
            inputs={"SP.DYN.LE00.IN": {"JPN": _entradas(jpn, anos)}},
        )
    )

    # N-07 — o ano do MÁXIMO de uma série (EN).
    bra = await s("AG.LND.FRLS.HA", "BRA")
    ano_max = max(bra, key=bra.get)
    out.append(
        _base(
            "N-07",
            "In which year did Brazil record its highest tree cover loss?",
            "en",
            expected_answer=ano_max,
            expected_value_of_that_year=bra[ano_max],
            answer_is_a_year=True,
            indicator_code="AG.LND.FRLS.HA",
            inputs={"AG.LND.FRLS.HA": {"BRA": _entradas(bra, [ano_max])}},
        )
    )

    # N-08 — o ano do MÍNIMO de uma série (PT).
    gha_pm = await s("EN.ATM.PM25.MC.M3", "GHA")
    ano_min = min(gha_pm, key=gha_pm.get)
    out.append(
        _base(
            "N-08",
            "Em que ano foi mais baixa a exposição média a partículas PM2.5 no Gana?",
            "pt",
            expected_answer=ano_min,
            expected_value_of_that_year=gha_pm[ano_min],
            answer_is_a_year=True,
            indicator_code="EN.ATM.PM25.MC.M3",
            inputs={"EN.ATM.PM25.MC.M3": {"GHA": _entradas(gha_pm, [ano_min])}},
        )
    )

    # N-09 — qual de três tem o valor MAIS BAIXO num ano (EN).
    pm = {p: await s("EN.ATM.PM25.MC.M3", p) for p in ("FRA", "POL", "ITA")}
    out.append(
        _base(
            "N-09",
            "Which had the lowest mean annual exposure to PM2.5 air pollution in "
            "2019: France, Poland or Italy?",
            "en",
            expected_answer=min(pm, key=lambda p: pm[p][2019]),
            indicator_code="EN.ATM.PM25.MC.M3",
            inputs={"EN.ATM.PM25.MC.M3": {p: _entradas(v, [2019]) for p, v in pm.items()}},
        )
    )

    # N-10 — variação desde um ano, FIM ABERTO (EN). O fim é o último ano com dados.
    gha = await s("SH.DYN.MORT", "GHA")
    ultimo = max(a for a in gha if a < este_ano)
    out.append(
        _base(
            "N-10",
            "By what percentage has Ghana's under-5 mortality rate changed since 2000?",
            "en",
            expected_value=_pct(gha[2000], gha[ultimo]),
            latest_year_used_for_expected=ultimo,
            indicator_code="SH.DYN.MORT",
            inputs={"SH.DYN.MORT": {"GHA": _entradas(gha, [2000, ultimo])}},
        )
    )

    # N-11 — a variação de DOIS países, as duas pedidas (PT).
    tfr = {p: await s("SP.DYN.TFRT.IN", p) for p in ("IND", "NGA")}
    out.append(
        _base(
            "N-11",
            "Quanto variou, em percentagem, a taxa de fertilidade da Índia e da "
            "Nigéria entre 2000 e 2020?",
            "pt",
            expected_results=[
                {"country_code": p, "value": _pct(v[2000], v[2020])} for p, v in tfr.items()
            ],
            indicator_code="SP.DYN.TFRT.IN",
            inputs={"SP.DYN.TFRT.IN": {p: _entradas(v, [2000, 2020]) for p, v in tfr.items()}},
        )
    )

    # N-12 — índice com base, qual cresceu mais, fim fixo (EN).
    elc = {p: await s("EG.ELC.ACCS.ZS", p) for p in ("KEN", "ETH")}
    indice = {p: v[2020] / v[2010] * 100 for p, v in elc.items()}
    out.append(
        _base(
            "N-12",
            "Index Kenya's and Ethiopia's access to electricity to 2010 = 100 and say "
            "which grew more by 2020.",
            "en",
            expected_answer=max(indice, key=indice.get),
            indicator_code="EG.ELC.ACCS.ZS",
            inputs={"EG.ELC.ACCS.ZS": {p: _entradas(v, [2010, 2020]) for p, v in elc.items()}},
        )
    )

    # N-13 — diferença ao longo do tempo, em pontos percentuais (PT). Positiva:
    # a pergunta é "quantos pontos aumentou", fim menos início.
    prt = await s("EG.FEC.RNEW.ZS", "PRT")
    out.append(
        _base(
            "N-13",
            "Quantos pontos percentuais aumentou o peso das energias renováveis no "
            "consumo final de energia em Portugal entre 2005 e 2020?",
            "pt",
            expected_value=prt[2020] - prt[2005],
            indicator_code="EG.FEC.RNEW.ZS",
            inputs={"EG.FEC.RNEW.ZS": {"PRT": _entradas(prt, [2005, 2020])}},
        )
    )

    # N-14 — média numa janela RELATIVA (EN). Como o D-03: o valor é
    # ilustrativo e o caso exige que a resposta DECLARE os anos.
    mex = await s("SL.UEM.TOTL.ZS", "MEX")
    janela = [a for a in range(este_ano - 5, este_ano) if a in mex]
    out.append(
        _base(
            "N-14",
            "What was Mexico's average unemployment rate over the last five years?",
            "en",
            expected_value=sum(mex[a] for a in janela) / len(janela),
            window_used_for_expected=janela,
            requires_window_declared=True,
            indicator_code="SL.UEM.TOTL.ZS",
            inputs={"SL.UEM.TOTL.ZS": {"MEX": _entradas(mex, janela)}},
        )
    )
    return out


async def main() -> None:
    configure_logging()
    async with httpx.AsyncClient(timeout=60.0) as cliente:
        derivadas = await casos(cliente)
    cabecalho = f"""# Derivadas EXTRA — contra o overfit aos 11 do golden dataset.
#
# GERADO por scripts/build_derived_extra.py em {datetime.date.today()}. Valores de
# httpx DIRECTO contra a API do World Bank; contas em Python simples no script.
# Conjunto de DESENVOLVIMENTO: não é o holdout.

cases:
"""
    corpo = _yaml(derivadas, 1)
    OUT.write_text(cabecalho + corpo + "\n")
    print(f"escrito em {OUT}: {len(derivadas)} casos")


if __name__ == "__main__":
    asyncio.run(main())

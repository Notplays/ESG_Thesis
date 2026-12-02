"""Addressing a number inside a tool result (ADR 103).

The point of every test here is the same: a reference either resolves to
the number that is really in the result, or to nothing at all. It never
falls back to what the model said the number was.
"""

import pytest

from src.agents import value_refs, verifier
from src.models.state import ESGQueryState

_BUNDLES = {
    "indicator_code": "EN.ATM.PM25.MC.M3",
    "bundles": [
        {
            "indicator_code": "EN.ATM.PM25.MC.M3",
            "country_code": "BRA",
            "values": {"2021": 13.5, "2022": 14.946},
        },
        {
            "indicator_code": "EN.ATM.PM25.MC.M3",
            "country_code": "PRT",
            "values": {"2022": 8.1},
        },
    ],
}
_ACROSS = {"indicator_code": "X", "year": "2022", "values": {"BRA": 14.946, "PRT": 8.1}}
_SURVEY = {
    "country_code": "BRA",
    "values": {"EN.ATM.PM25.MC.M3": {"year": "2022", "value": 14.946}, "OTHER": None},
}


def test_a_bundle_is_addressed_by_country_and_year():
    assert value_refs.resolve(_BUNDLES, {"country_code": "BRA", "year": "2022"}) == 14.946
    assert value_refs.resolve(_BUNDLES, {"country_code": "PRT", "year": "2022"}) == 8.1


def test_an_ambiguous_address_resolves_to_nothing():
    """Two countries in the result and no country named: guessing would be
    the whole failure this mechanism removes."""
    assert value_refs.resolve(_BUNDLES, {"year": "2022"}) is None


def test_a_year_the_series_does_not_have_resolves_to_nothing():
    assert value_refs.resolve(_BUNDLES, {"country_code": "PRT", "year": "1999"}) is None


def test_the_year_may_be_omitted_when_the_series_holds_one_value():
    assert value_refs.resolve(_BUNDLES, {"country_code": "PRT"}) == 8.1


def test_a_cross_country_result_is_addressed_by_country():
    assert value_refs.resolve(_ACROSS, {"country_code": "BRA"}) == 14.946


def test_a_survey_result_is_addressed_by_indicator():
    assert value_refs.resolve(_SURVEY, {"indicator_code": "EN.ATM.PM25.MC.M3"}) == 14.946
    assert value_refs.resolve(_SURVEY, {"indicator_code": "OTHER"}) is None


def test_a_survey_year_that_does_not_match_resolves_to_nothing():
    """ "Latest" differs per indicator, so a mismatched year means the model
    is citing a year this indicator does not hold."""
    assert (
        value_refs.resolve(_SURVEY, {"indicator_code": "EN.ATM.PM25.MC.M3", "year": "2010"}) is None
    )


def test_an_analysis_result_is_addressed_by_its_call_alone():
    analysis = {"code": "print(x)", "output": 42.0, "stdout": "", "error": None}
    assert value_refs.resolve(analysis, {}) == 42.0


def test_an_errored_result_resolves_to_nothing():
    assert value_refs.resolve({"error": "api_timeout"}, {"country_code": "BRA"}) is None


def _state(cited: list[dict], results: dict) -> ESGQueryState:
    return {
        "trace_id": "t1",
        "final_answer": "Foi {v1}.",
        "cited_values": cited,
        "tool_call_results": results,
    }


@pytest.mark.asyncio
async def test_the_address_wins_over_the_number_the_model_typed():
    """The declared value is a cross-check, never what the reader sees."""
    state = _state(
        [
            {
                "placeholder": "v1",
                "value": 99.9,
                "source_tool_call_id": "c1",
                "country_code": "BRA",
                "year": "2022",
            }
        ],
        {"c1": _BUNDLES},
    )

    result = await verifier.run(state)

    assert result["cited_values"][0]["value"] == 14.946
    assert result["verification"].reference_mismatch_count == 1
    assert result["verification"].verified_count == 1


@pytest.mark.asyncio
async def test_an_address_that_points_at_nothing_leaves_a_gap():
    """Never fall back to the declared number — a visible gap is the
    intended failure mode."""
    state = _state(
        [
            {
                "placeholder": "v1",
                "value": 99.9,
                "source_tool_call_id": "c1",
                "country_code": "BRA",
                "year": "1900",
            }
        ],
        {"c1": _BUNDLES},
    )

    result = await verifier.run(state)

    assert result["cited_values"][0]["unresolved"] is True
    assert result["verification"].reference_unresolved_count == 1
    assert result["verification"].verified_count == 0


@pytest.mark.asyncio
async def test_an_invented_call_id_does_not_defeat_a_correct_address():
    """Measured live (ADR 103): the model wrote
    "call_fetch_indicator_data" as the source id — a description, not an
    id — while country, indicator and year were exactly right. Keying on
    the id it names turned every citation into a gap."""
    state = _state(
        [
            {
                "placeholder": "v1",
                "value": 14.946,
                "source_tool_call_id": "call_fetch_indicator_data",
                "country_code": "BRA",
                "indicator_code": "EN.ATM.PM25.MC.M3",
                "year": "2022",
            }
        ],
        {"call_real_xyz": _BUNDLES},
    )

    result = await verifier.run(state)

    cited = result["cited_values"][0]
    assert cited["value"] == 14.946
    assert cited["source_tool_call_id"] == "call_real_xyz"
    assert result["verification"].reference_resolved_count == 1
    assert result["verification"].repaired_source_count == 1


def test_an_address_two_results_answer_differently_resolves_to_nothing():
    other = {
        "bundles": [
            {
                "indicator_code": "EN.ATM.PM25.MC.M3",
                "country_code": "BRA",
                "values": {"2022": 99.9},
            }
        ]
    }
    resolved_id, value = value_refs.resolve_across(
        {"c1": _BUNDLES, "c2": other}, {"country_code": "BRA", "year": "2022"}
    )

    assert (resolved_id, value) == (None, None)


_ANALYSIS = {"code": "print(x)", "output": 12.4, "stdout": "", "error": None}


@pytest.mark.asyncio
async def test_a_computed_value_is_addressed_by_its_own_call():
    """ADR 103: a derived number has no country and no year, so without
    this it fell back to the old path — the model declaring a figure that
    exists nowhere in the source data, which is the riskiest case."""
    state = _state(
        [{"placeholder": "v1", "value": 99.9, "source_tool_call_id": "c1"}], {"c1": _ANALYSIS}
    )

    result = await verifier.run(state)

    assert result["cited_values"][0]["value"] == 12.4
    assert result["verification"].reference_resolved_count == 1
    assert result["verification"].reference_mismatch_count == 1


@pytest.mark.asyncio
async def test_an_invented_id_finds_the_only_analysis_of_the_turn():
    """The declared value disambiguates WHICH result was meant; the number
    written still comes from the result."""
    state = _state(
        [{"placeholder": "v1", "value": 12.4, "source_tool_call_id": "call_run_analysis"}],
        {"c1": _ANALYSIS},
    )

    result = await verifier.run(state)

    assert result["cited_values"][0]["value"] == 12.4
    assert result["cited_values"][0]["source_tool_call_id"] == "c1"
    assert result["verification"].reference_resolved_count == 1


@pytest.mark.asyncio
async def test_an_invented_id_picks_the_analysis_whose_output_matches():
    """Substitui uma regra anterior que exigia UMA só análise no turno.
    Medido ao vivo (ADR 106): uma pergunta derivada faz quatro, e essa regra
    transformava a citação em lacuna. O valor declarado escolhe QUAL
    análise; o número escrito continua a vir do resultado."""
    other = {"code": "print(y)", "output": 55.5, "stdout": "", "error": None}
    state = _state(
        [{"placeholder": "v1", "value": 12.4, "source_tool_call_id": "call_run_analysis"}],
        {"c1": _ANALYSIS, "c2": other},
    )

    result = await verifier.run(state)

    assert result["verification"].reference_resolved_count == 1
    assert result["cited_values"][0]["value"] == 12.4
    assert result["cited_values"][0]["source_tool_call_id"] == "c1"


def test_a_bare_output_dict_is_not_an_analysis_result():
    """Requiring `code` too keeps other tools, and the older hand-built
    fixtures, on the legacy path."""
    assert value_refs.resolve({"output": 4.2}, {}) is None
    assert value_refs.resolve(_ANALYSIS, {}) == 12.4


def test_a_derived_value_resolves_even_with_several_analyses_in_the_turn():
    """Measured live (ADR 106): one percentage-change question made FOUR
    run_analysis calls, so the old "exactly one analysis" rule refused and
    the citation became a gap. The declared value picks WHICH analysis; the
    number written still comes from the result."""
    pool = {
        "c1": _BUNDLES,
        "a1": {"code": "x", "output": 12.109365, "stdout": "", "error": None},
        "a2": {"code": "x", "output": 11.2, "stdout": "", "error": None},
        "a3": {"code": "x", "output": 9.9, "stdout": "", "error": None},
    }
    cited = {
        "value": 12.109365,
        "source_tool_call_id": "call_inventado",
        "country_code": "BRA",
        "indicator_code": "EN.ATM.PM25.MC.M3",
    }

    assert value_refs.addresses_analysis(pool, cited) is True
    assert value_refs.resolve_across(pool, cited) == ("a1", 12.109365)


def test_a_derived_value_that_matches_no_analysis_stays_a_gap():
    """The declared value only DISAMBIGUATES. A number that is in no
    analysis output is not blessed into existence by being declared."""
    pool = {"a1": {"code": "x", "output": 12.1, "stdout": "", "error": None}}
    cited = {"value": 999.0, "source_tool_call_id": "call_inventado"}

    assert value_refs.addresses_analysis(pool, cited) is False
    assert value_refs.resolve_across(pool, cited) == (None, None)


# --- as duas causas reais das moradas por resolver (ADR 116) ---------------

_ENTRE_PAISES_2022 = {
    "indicator_code": "EN.ATM.PM25.MC.M3",
    "year": "2022",
    "values": {"BRA": 14.946, "PRT": 9.244},
}


def test_a_cross_country_result_does_not_answer_another_years_address():
    """Medido: um resultado entre países de 2022 respondia a uma morada de
    2018. Como o bundle correto dava outro valor, a resolução via duas
    respostas e desistia — três valores de um turno ficaram por resolver."""
    assert value_refs.resolve(_ENTRE_PAISES_2022, {"country_code": "BRA", "year": "2018"}) is None
    assert value_refs.resolve(_ENTRE_PAISES_2022, {"country_code": "BRA", "year": "2022"}) == 14.946


def test_the_right_year_is_no_longer_ambiguous_against_a_cross_country_result():
    pool = {
        "c_mapa": _ENTRE_PAISES_2022,
        "c_bundle": {
            "bundles": [
                {
                    "indicator_code": "EN.ATM.PM25.MC.M3",
                    "country_code": "BRA",
                    "values": {"2018": 13.331, "2022": 14.946},
                }
            ]
        },
    }

    assert value_refs.resolve_across(pool, {"country_code": "BRA", "year": "2018"}) == (
        "c_bundle",
        13.331,
    )


def test_a_composite_analysis_output_is_addressable():
    """Medido: uma comparação entre países devolveu
    {"changes": {"BRA": 1.61, "PRT": -0.44}}, e o matcher só lia escalares —
    nenhuma das citações derivadas resolvia."""
    analise = {
        "code": "x",
        "output": {"changes": {"BRA": 1.6143825491851995, "PRT": -0.4425738278263296}},
        "stdout": "",
        "error": None,
    }
    pool = {"a1": analise}

    assert value_refs.resolve_across(pool, {"value": 1.6143825491851995}) == (
        "a1",
        1.6143825491851995,
    )
    assert value_refs.resolve_across(pool, {"value": -0.4425738278263296}) == (
        "a1",
        -0.4425738278263296,
    )


def test_a_number_in_no_analysis_output_still_resolves_to_nothing():
    """O valor declarado escolhe QUAL número, nunca cria um."""
    analise = {"code": "x", "output": {"changes": {"BRA": 1.61}}, "stdout": "", "error": None}

    assert value_refs.resolve_across({"a1": analise}, {"value": 999.0}) == (None, None)


def test_a_normalised_value_is_read_from_the_analysis_not_from_the_bundle():
    """Observado ao vivo (ADR 178): numa pergunta "por milhão de habitantes" o
    modelo declarou o valor normalizado e endereçou o bundle do fetch, que
    resolve para o total bruto. A morada resolvia, logo a análise nunca era
    consultada, e saía 3290645 sob a frase "por milhão de habitantes"."""
    resultados = {
        "call_fetch": {
            "bundles": [
                {
                    "indicator_code": "AG.LND.FRLS.HA",
                    "country_code": "BRA",
                    "values": {"2020": 3290645.0},
                }
            ]
        },
        "call_analysis": {"code": "...", "output": 15770.304425398608},
    }
    cited = {
        "value": 15770.304425398608,
        "source_tool_call_id": "call_fetch",
        "indicator_code": "AG.LND.FRLS.HA",
        "country_code": "BRA",
        "year": 2020,
    }
    assert value_refs.resolve_across(resultados, cited) == (
        "call_analysis",
        15770.304425398608,
    )


def test_a_declared_value_that_matches_nothing_computed_never_moves_the_address():
    """A rede não é um caminho de volta ao valor declarado: sem uma análise cujo
    output seja exactamente aquele número, a morada manda."""
    resultados = {
        "call_fetch": {
            "bundles": [
                {"indicator_code": "X", "country_code": "BRA", "values": {"2020": 3290645.0}}
            ]
        },
        "call_analysis": {"code": "...", "output": 999.0},
    }
    cited = {
        "value": 15770.3,  # nem o bundle nem a análise
        "source_tool_call_id": "call_fetch",
        "indicator_code": "X",
        "country_code": "BRA",
        "year": 2020,
    }
    assert value_refs.resolve_across(resultados, cited) == ("call_fetch", 3290645.0)


def test_a_named_scalar_resolves_against_the_result_that_carries_it():
    """Observado ao vivo (ADR 179): perguntado que grupos consegue analisar, o
    modelo escreveu {v1} e citou a CONTAGEM. Não é um ponto de dados — não tem
    país, indicador nem ano — e por isso nenhum dos ramos por morada o lia."""
    resultados = {"call_regions": {"regions": [{"code": "EU"}], "count": 12}}
    cited = {"value": 12, "source_tool_call_id": "call_regions", "field": "count"}
    assert value_refs.resolve_across(resultados, cited) == ("call_regions", 12.0)


def test_only_the_closed_list_of_scalars_is_addressable():
    """Qualquer chave numérica de topo abriria a porta a um número escolhido por
    coincidir com o declarado."""
    resultados = {"call_x": {"count": 12, "iteration_count": 7}}
    cited = {"value": 7, "source_tool_call_id": "call_x", "field": "iteration_count"}
    assert value_refs.resolve_across(resultados, cited) == (None, None)


def test_a_named_scalar_is_read_from_the_result_even_when_the_declared_value_is_wrong():
    """A regra de sempre: o valor declarado não é o número escrito."""
    resultados = {"call_regions": {"regions": [], "count": 12}}
    cited = {"value": 99, "source_tool_call_id": "call_regions", "field": "count"}
    assert value_refs.resolve_across(resultados, cited) == ("call_regions", 12.0)


def test_list_regions_carries_the_count_the_model_cites():
    import asyncio

    from src.agents import tools_registry

    resultado = asyncio.run(tools_registry.list_regions({}, {}))
    assert resultado.content["count"] == len(resultado.content["regions"])
    assert resultado.content["count"] > 0
    # ADR 366: a nota que diz para o citar vai ao lado do número.
    assert "`count`" in resultado.content["count_note"]


def _resultado_com_bundle(**extra):
    return {
        "call_fetch": {
            "indicator_code": "AG.LND.FRST.ZS",
            "coverage_ratio": 0.2,  # o PIOR de todos os bundles
            "bundles": [
                {
                    "indicator_code": "AG.LND.FRST.ZS",
                    "country_code": "BRA",
                    "values": {"1990": 65.4, "2023": 58.9},
                    "coverage_ratio": 0.9,
                    "first_year": 1990,
                    "last_year": 2023,
                    **extra,
                }
            ],
        }
    }


def test_the_first_and_last_year_of_a_series_are_addressable():
    """Medido (M-14, ADR 180): o modelo cita até onde a série chega, e esses anos
    existem APENAS dentro do bundle. A resposta saía com três marcadores crus."""
    for campo, esperado in (("first_year", 1990.0), ("last_year", 2023.0)):
        cited = {
            "value": esperado,
            "source_tool_call_id": "call_fetch",
            "field": campo,
            "country_code": "BRA",
            "indicator_code": "AG.LND.FRST.ZS",
        }
        assert value_refs.resolve_across(_resultado_com_bundle(), cited) == ("call_fetch", esperado)


def test_the_bundle_coverage_wins_over_the_worst_of_the_result():
    """O `coverage_ratio` do topo é o PIOR de todos os bundles: devolvê-lo a uma
    citação que nomeia um país seria dar a cobertura de outro país."""
    cited = {
        "value": 0.9,
        "source_tool_call_id": "call_fetch",
        "field": "coverage_ratio",
        "country_code": "BRA",
    }
    assert value_refs.resolve_across(_resultado_com_bundle(), cited) == ("call_fetch", 0.9)


def test_without_a_country_the_result_level_coverage_is_used():
    """Sem país na morada, o número do conjunto é o do conjunto."""
    resultado = {"call_fetch": {"coverage_ratio": 0.2, "bundles": []}}
    cited = {"value": 0.2, "source_tool_call_id": "call_fetch", "field": "coverage_ratio"}
    assert value_refs.resolve_across(resultado, cited) == ("call_fetch", 0.2)


def test_the_single_number_of_a_result_without_data_points_resolves_without_a_field():
    """Medido (M-13, ADR 180): mesmo com o prompt a nomear `count`, o modelo
    endereça a contagem como `field: "value"`. Um list_regions tem exactamente um
    número — exigir o nome certo é exigir que ele acerte no nome de uma coisa que
    só pode ser uma. Mesma lógica do `_only_non_null`."""
    resultados = {"call_r": {"regions": [{"code": "EU"}], "count": 14}}
    cited = {"value": 14, "source_tool_call_id": "call_r", "field": "value"}
    assert value_refs.resolve_across(resultados, cited) == ("call_r", 14.0)
    # E sem `field` nenhum, que é o caso por omissão.
    assert value_refs.resolve_across(resultados, {"source_tool_call_id": "call_r"}) == (
        "call_r",
        14.0,
    )


def test_a_result_with_data_points_never_falls_back_to_its_scalars():
    """Num resultado com série, um `{vN}` sem `field` quer um VALOR — devolver a
    cobertura seria trocar o número da resposta por outro."""
    resultados = {
        "call_f": {
            "coverage_ratio": 0.9,
            "bundles": [
                {"country_code": "BRA", "values": {"2023": 58.9}, "coverage_ratio": 0.9},
            ],
        }
    }
    cited = {"value": 0.9, "source_tool_call_id": "call_f", "country_code": "BRA"}
    # Resolve o valor da série (um só, sem ano), nunca o 0.9.
    assert value_refs.resolve_across(resultados, cited) == ("call_f", 58.9)


def test_two_scalars_and_no_field_is_a_gap():
    """Ambíguo continua a ser lacuna."""
    resultados = {"call_x": {"count": 3, "coverage_ratio": 0.5}}
    assert value_refs.resolve_across(resultados, {"source_tool_call_id": "call_x"}) == (None, None)


def test_a_named_address_that_does_not_resolve_still_reaches_the_analysis():
    """O buraco da ADR 212: havia TRÊS situações e só duas tratadas. Com a morada
    nomeada a EXISTIR mas a não resolver, nem o ramo da preferência pela análise
    (que exige que resolva) nem o do id inventado (que exigia `preferred is
    None`) a consultavam, e o ciclo final ignora análises de propósito.

    Medido no D-02: a citação declara 7910 — a queda CALCULADA entre 2015 e 2020
    — e nomeia o resultado do fetch, onde esse número não está. Quatro corridas
    em quatro entregaram o marcador vazio."""
    resultados = {
        "call_fetch": {
            "indicator_code": "AG.LND.FRLS.HA",
            "bundles": [
                {
                    "indicator_code": "AG.LND.FRLS.HA",
                    "country_code": "ZAF",
                    "values": {"2015": 70137, "2020": 62227},
                }
            ],
        },
        "call_calc": {
            "code": "result = 70137 - 62227",
            "output": 7910,
            "stdout": "",
            "error": None,
            "method_description": "",
            "formula": "2015 - 2020",
            "formula_with_values": "70137 - 62227",
        },
    }
    # A morada nomeada EXISTE (o fetch) e não resolve: 7910 não é nenhum dos
    # seus pontos de dados.
    cited = {"value": 7910, "source_tool_call_id": "call_fetch", "country_code": "ZAF"}

    origem, valor = value_refs.resolve_across(resultados, cited)

    assert origem == "call_calc"
    assert valor == 7910


def test_a_declared_value_that_matches_no_analysis_stays_a_gap():
    """A porta continua estreita: o valor declarado escolhe QUAL análise, nunca
    cria uma. Sem análise que lhe corresponda, é lacuna."""
    resultados = {
        "call_fetch": {
            "bundles": [{"country_code": "ZAF", "values": {"2015": 70137, "2020": 62227}}]
        },
        "call_calc": {"output": 1234, "error": None, "code": "", "stdout": ""},
    }
    cited = {"value": 7910, "source_tool_call_id": "call_fetch", "country_code": "ZAF"}

    assert value_refs.resolve_across(resultados, cited) == (None, None)


# --- o cálculo casa-se pelas MORADAS, não pelo número (ADR 284) ------------


def _entradas_d08(pais):
    return [
        {
            "source_tool_call_id": "f1",
            "country_code": pais,
            "indicator_code": "SH.DYN.MORT",
            "year": ano,
        }
        for ano in ("2000", "2022")
    ]


def _calculo_de(pais, saida=21.627):
    return {
        "output": saida,
        "code": "# index_to_base",
        "operation": "index_to_base",
        "inputs_used": [{**e, "value": 1.0} for e in _entradas_d08(pais)],
    }


def _citacao(marcador, pais, valor=21.627):
    return {
        "placeholder": marcador,
        "value": valor,
        "kind": "computed",
        "country_code": pais,
        "inputs": _entradas_d08(pais),
    }


def test_um_numero_certo_do_pais_errado_deixa_de_passar():
    """Medido ao vivo no D-08: duas citações declararam o MESMO valor (21.627)
    com inputs de países DIFERENTES, e as duas foram dadas por verificadas —
    `verificados: 2`, `desfecho: correto`. O modelo fez UMA conta e citou-a
    duas vezes; nunca calculou o Vietname. A resposta saiu a dizer que os dois
    países tinham o mesmo índice.

    O casamento era pelo valor declarado, e isso é cego à ENTIDADE."""
    resultados = {"t-pre-calc-0": _calculo_de("ETH"), "f1": {"bundles": []}}
    assert value_refs._matching_analysis(resultados, _citacao("v1", "ETH")) is not None
    # A do Vietname fica sem morada: lacuna VISÍVEL em vez de número confiante.
    assert value_refs._matching_analysis(resultados, _citacao("v2", "VNM")) is None


def test_com_a_conta_dos_dois_paises_as_duas_resolvem():
    """E quando as contas existem, cada citação vai à sua — mesmo que os
    valores coincidam, que é o caso legítimo que a regra não pode quebrar."""
    resultados = {
        "t-pre-calc-0": _calculo_de("ETH"),
        "t-pre-calc-1": _calculo_de("VNM"),
        "f1": {"bundles": []},
    }
    eth = value_refs._matching_analysis(resultados, _citacao("v1", "ETH"))
    vnm = value_refs._matching_analysis(resultados, _citacao("v2", "VNM"))
    assert eth is not None and vnm is not None
    assert eth[0] != vnm[0]  # cálculos DIFERENTES, apesar do mesmo número


def test_uma_analise_sem_moradas_continua_a_casar_pelo_valor():
    """O `run_analysis` recebe o bloco de dados inteiro e não declara moradas:
    para ele o casamento pelo valor é o único que existe, e tem de continuar a
    funcionar (ADR 106)."""
    resultados = {"call_a": {"output": 15.18, "code": "# gerado"}, "f1": {"bundles": []}}
    citada = {"placeholder": "v1", "value": 15.18, "kind": "computed"}
    assert value_refs._matching_analysis(resultados, citada) == ("call_a", 15.18)


def test_as_moradas_ignoram_os_valores():
    """O `inputs_used` do `compute` traz o valor lido em cada morada; a
    comparação é só sobre a morada."""
    com_valor = [{"country_code": "ETH", "indicator_code": "X", "year": "2000", "value": 144.0}]
    sem_valor = [{"country_code": "ETH", "indicator_code": "X", "year": "2000"}]
    assert value_refs._moradas(com_valor) == value_refs._moradas(sem_valor)


def _calculo_zaf(output: float, operacao: str) -> dict:
    return {
        "output": output,
        "code": f"# {operacao}",
        "operation": operacao,
        "inputs_used": [
            {"country_code": "ZAF", "indicator_code": "AG.LND.FRLS.HA", "year": a, "value": v}
            for a, v in (("2015", 70157.0), ("2020", 62247.0))
        ],
    }


def _citacao_zaf(valor: float) -> dict:
    return {
        "placeholder": "v2",
        "value": valor,
        "kind": "computed",
        "source_tool_call_id": "call_fetch",
        "inputs": [
            {"country_code": "ZAF", "indicator_code": "AG.LND.FRLS.HA", "year": a}
            for a in ("2015", "2020")
        ],
    }


def test_dois_calculos_nas_mesmas_moradas_o_declarado_escolhe():
    """ADR 310, D-02: "fell by {v1} hectares, a {v2} percent change" — as duas
    saíam −7910 porque a ligação devolvia o PRIMEIRO cálculo das moradas."""
    resultados = {
        "a": _calculo_zaf(-7910.0, "change"),
        "b": _calculo_zaf(-11.2748, "percent_change"),
    }
    assert value_refs._matching_analysis(resultados, _citacao_zaf(-11.27)) == ("b", -11.2748)
    assert value_refs._matching_analysis(resultados, _citacao_zaf(-7910)) == ("a", -7910.0)


def test_dois_calculos_nas_mesmas_moradas_sem_escolha_e_lacuna():
    resultados = {
        "a": _calculo_zaf(-7910.0, "change"),
        "b": _calculo_zaf(-11.2748, "percent_change"),
    }
    assert value_refs._matching_analysis(resultados, _citacao_zaf(42.0)) is None


def test_an_address_serving_several_series_is_chosen_by_the_declared_value():
    """ADR 320, T-12: "BRA, 2021" sem indicador, num turno com várias séries de
    emissões — a morada era ambígua e o marcador saía "—"."""
    resultados = {
        "call_a": {
            "bundles": [
                {"country_code": "BRA", "indicator_code": "A", "values": {"2021": 1292345.0}}
            ]
        },
        "call_b": {
            "bundles": [{"country_code": "BRA", "indicator_code": "B", "values": {"2021": 6.1}}]
        },
    }
    citacao = {"placeholder": "v1", "value": 1292345, "country_code": "BRA", "year": "2021"}
    assert value_refs.resolve_across(resultados, citacao) == ("call_a", 1292345.0)
    assert value_refs.resolve_across(resultados, {**citacao, "value": 42}) == (None, None)


def test_a_part_copy_reads_its_address_never_the_analysis():
    """ADR 322, N-04: {v1:start_value} herdava o declarado do pai (10.98, a
    variação), que casava com o output da análise — "subiu de 10.98% em 2010
    para 10.98% em 2023", `verified`."""
    resultados = {
        "call_f": {
            "bundles": [
                {
                    "country_code": "ITA",
                    "indicator_code": "SG.GEN.PARL.ZS",
                    "values": {"2010": 21.269841, "2023": 32.25},
                }
            ]
        },
        "call_ra": {"output": 10.980159, "code": "result = b - a"},
    }
    copia = {
        "placeholder": "v1_start_value",
        "value": 10.980159,
        "kind": "measured",
        "e_parte": True,
        "country_code": "ITA",
        "indicator_code": "SG.GEN.PARL.ZS",
        "year": "2010",
        "source_tool_call_id": "call_f",
    }
    assert value_refs.resolve_across(resultados, copia) == ("call_f", 21.269841)


def test_a_year_inside_the_output_is_an_address_not_a_value():
    """ADR 386, HD-13: o output `{"year": 2016, "value": 2422066}` e o modelo a
    declarar 2016 — a citação casava com o ANO e a resposta dizia "2016
    hectares"."""
    from src.agents import value_refs

    resultados = {"call_a": {"code": "x", "output": {"year": 2016, "value": 2422066.0}}}
    assert value_refs._matching_analysis(resultados, {"value": 2016}) is None
    assert value_refs._matching_analysis(resultados, {"value": 2422066}) == (
        "call_a",
        2422066.0,
    )


def test_a_measured_point_is_not_read_from_an_analysis_output():
    """ADR 386, HD-13: o output da análise era o ANO (2016), e a citação medida
    dos hectares de 2016 nomeava essa análise — "2016 hectares"."""
    from src.agents import value_refs

    analise = {"code": "x", "output": 2016}
    medido = {"kind": "measured", "country_code": "IDN", "year": "2016", "field": "value"}
    assert value_refs.resolve(analise, medido) is None
    assert value_refs.resolve(analise, {"kind": "computed"}) == 2016.0


def test_the_address_finds_the_series_when_the_named_analysis_does_not_serve():
    from src.agents import value_refs

    resultados = {
        "analise": {"code": "x", "output": 2016},
        "fetch": {
            "bundles": [
                {
                    "country_code": "IDN",
                    "indicator_code": "AG.LND.FRLS.HA",
                    "values": {"2016": 2422066.0},
                }
            ]
        },
    }
    citado = {
        "kind": "measured",
        "country_code": "IDN",
        "indicator_code": "AG.LND.FRLS.HA",
        "year": "2016",
        "field": "value",
        "source_tool_call_id": "analise",
    }
    assert value_refs.resolve_across(resultados, citado) == ("fetch", 2422066.0)
    # E com o modelo a declarar o ANO como valor, de qualquer das fontes.
    for fonte in ("analise", "fetch"):
        com_ano = {**citado, "value": 2016, "source_tool_call_id": fonte}
        assert value_refs.resolve_across(resultados, com_ano) == ("fetch", 2422066.0)

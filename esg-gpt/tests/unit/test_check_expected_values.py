"""O extractor de âncoras do confronto com a fonte.

A parte pura do `scripts/thesis/check_expected_values.py`. O `inputs` das derivadas
tinha forma variável e sem o ano ao lado do valor: "este número não está na
série" significava uma REVISÃO da fonte num caso (HD-07, valores crus) e um
número CALCULADO noutro (D-02, uma diferença), e a estrutura não distinguia os
dois — etiquetei mal os dois à primeira. Os geradores passaram a escrever uma
forma só, com o ano, e é isso que estes testes fixam."""

import pathlib

from scripts.thesis.check_expected_values import _ancoras, _casos


def test_the_single_shape_is_indicator_country_year_value():
    inputs = {"EN.GHG.ALL.MT.CE.AR5": {"BRA": {"2010": 1110.0271, "2022": 1278.5422}}}
    assert set(_ancoras(inputs)) == {
        ("EN.GHG.ALL.MT.CE.AR5", "BRA", 2010, 1110.0271),
        ("EN.GHG.ALL.MT.CE.AR5", "BRA", 2022, 1278.5422),
    }


def test_two_indicators_in_the_same_case_are_both_read():
    """A forma do D-09: um indicador e o seu denominador."""
    inputs = {
        "EN.GHG.ALL.MT.CE.AR5": {"POL": {"2024": 348.195}},
        "NY.GDP.MKTP.CD": {"POL": {"2024": 917767106146.761}},
    }
    assert len(_ancoras(inputs)) == 2


def test_a_country_at_the_top_level_is_not_guessed_at():
    """O indicador vem SEMPRE da chave de topo. A forma antiga indexava por
    país e deixava o indicador no caso; adivinhá-la aqui era reabrir o ramo que
    produziu o relatório ilegível."""
    assert _ancoras({"VNM": {"2023": 5.785434}}) == []


def test_a_value_without_a_year_is_not_confronted():
    """A forma ANTIGA. Saltá-la em silêncio era o defeito; o chamador declara-a
    como ponto cego, e é por isso que ela tem de chegar aqui como lista vazia e
    não como um palpite."""
    assert _ancoras({"EG.USE.PCAP.KG.OE": {"CHL": 2059.276162}}) == []


def test_without_an_indicator_there_is_nothing_to_confront():
    assert _ancoras({"ZAF": {"2024": 85.018241}}) == []


def test_no_inputs_is_not_an_error():
    assert _ancoras(None) == []
    assert _ancoras({}) == []


def test_every_generated_derived_case_is_now_confrontable():
    """A razão de tudo isto: antes da normalização, dez derivadas não tinham
    `inputs` confrontáveis e quatro pares guardavam um número sem ano. Um caso
    novo que volte a entrar sem ano falha aqui, não numa corrida."""
    for ficheiro in (
        "evals/golden_dataset.yaml",
        "evals/retido1_dataset.yaml",
        "evals/retido2_dataset.yaml",
    ):
        for caso in _casos(pathlib.Path(ficheiro)):
            if caso.get("type") != "derived_analysis":
                continue
            assert _ancoras(caso.get("inputs")), caso["id"]


def test_the_generated_inputs_carry_a_year_for_every_value():
    """Nenhum valor de `inputs` sem o ano a que pertence — a invariante que
    torna o confronto com a fonte possível."""
    for ficheiro in (
        "evals/golden_dataset.yaml",
        "evals/retido1_dataset.yaml",
        "evals/retido2_dataset.yaml",
    ):
        for caso in _casos(pathlib.Path(ficheiro)):
            for indicador, por_pais in (caso.get("inputs") or {}).items():
                for pais, por_ano in por_pais.items():
                    assert isinstance(por_ano, dict), (caso["id"], indicador, pais)
                    assert all(str(a).isdigit() for a in por_ano), (caso["id"], indicador, pais)

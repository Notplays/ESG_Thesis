"""Inferred address: a prose number must come from a point its sentence agrees with."""

import pytest

from src.agents import morada_inferida as mi

RESULTADOS = {
    "f1": {
        "indicator_name": "Labor force participation rate (% of population ages 15-64)",
        "bundles": [
            {
                "indicator_code": "EG.ELC",
                "country_code": "AGO",
                "values": {"2021": 47.0, "2022": 48.5, "2023": None},
            },
            {"indicator_code": "EG.ELC", "country_code": "MOZ", "values": {"2022": 33.2}},
        ],
    }
}
STATE = {"tool_call_results": RESULTADOS, "locale": "en"}


@pytest.mark.parametrize(
    "texto",
    [
        "Access in Angola was 48.5% in 2022.",
        "It rose from 47.0% in 2021 to 48.5% in 2022.",
        "Angola 48.5% and Mozambique 33.2% in 2022.",
        "Access in Angola was 48.5% (latest value).",  # no year, nothing to compare
        "The rise was 1.5 points in 2022.",  # derived, no inferred address
        "Ages 15-64 in Angola, 2022: 48.5%.",  # 64 is part of the indicator name
    ],
)
def test_consistent_or_uncheckable_sentences_pass(texto: str) -> None:
    assert mi.problemas(STATE, texto) == []


@pytest.mark.parametrize(
    ("texto", "ponto"),
    [
        ("Access in Angola was 47.0% in 2022.", "AGO/2021"),  # value of another year
        ("Access in Angola was 48.5% in 2021.", "AGO/2022"),  # year changed in prose
        ("Access in Angola was 33.2% in 2022.", "MOZ/2022"),  # value of another country
    ],
)
def test_number_attributed_to_a_point_it_is_not_is_flagged(texto: str, ponto: str) -> None:
    (problema,) = mi.problemas(STATE, texto)
    assert ponto in problema


def test_country_is_only_checked_when_the_turn_has_several() -> None:
    um_pais = {"f1": {"bundles": [RESULTADOS["f1"]["bundles"][0]]}}
    assert mi.problemas({"tool_call_results": um_pais}, "Mozambique had 48.5% in 2022.") == []


def test_no_tool_results_means_nothing_to_check() -> None:
    assert mi.problemas({"tool_call_results": {}}, "Angola 47.0% in 2022.") == []


def test_without_a_year_the_number_must_be_the_latest_value() -> None:
    # R3: 47.0 is AGO/2021, but the latest value with data is 2022
    (problema,) = mi.problemas(STATE, "Access in Angola was 47.0% (latest value).")
    assert "AGO/2021" in problema


CONTA = {
    "f1": {
        "bundles": [
            {
                "indicator_code": "SP.POP.TOTL",
                "country_code": "ETH",
                "values": {"2013": 0.9, "2014": 1.0, "2024": 1.3},
            }
        ]
    },
    "c1": {
        "output": 30.602749664468227,
        "inputs_used": [
            {"country_code": "ETH", "indicator_code": "SP.POP.TOTL", "year": "2014", "value": 1.0},
            {"country_code": "ETH", "indicator_code": "SP.POP.TOTL", "year": "2024", "value": 1.3},
        ],
    },
}
STATE_CONTA = {"tool_call_results": CONTA, "locale": "en"}


@pytest.mark.parametrize(
    "texto",
    [
        "Ethiopia's population grew 30.603% between 2014 and 2024.",
        "Ethiopia's population grew 30.6% from 2014 to the latest year.",  # only years it read
        "Ethiopia's population grew 30.6% over the period.",  # no year
    ],
)
def test_calculated_value_with_consistent_years_passes(texto: str) -> None:
    assert mi.problemas(STATE_CONTA, texto) == []


def test_calculated_value_beside_a_year_it_did_not_use_is_flagged() -> None:
    (problema,) = mi.problemas(
        STATE_CONTA, "Ethiopia's population grew 30.603% between 2013 and 2024."
    )
    assert "2014-2024" in problema


def test_free_code_without_inputs_used_is_not_checked() -> None:
    estado = {"tool_call_results": {"a1": {"output": 30.6, "code": "x"}}}
    assert mi.problemas(estado, "It grew 30.6% between 2013 and 2024.") == []


def test_year_without_data_beside_a_calculation_passes() -> None:
    # 2012 has no data in the series, so "2012-2024" describes the window asked for
    assert mi.problemas(STATE_CONTA, "It grew 30.6% over 2012-2024 (data from 2014).") == []

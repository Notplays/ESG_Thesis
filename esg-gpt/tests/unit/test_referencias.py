"""Verifier v2 (src/agents/referencias.py): wrong-but-valid addresses are caught,
right answers pass."""

import pytest

from src.agents import referencias, verifier


def _fetch(indicador: str, series: dict[str, dict[str, float]]) -> dict:
    return {
        "indicator_code": indicador,
        "bundles": [
            {"indicator_code": indicador, "country_code": pais, "values": valores}
            for pais, valores in series.items()
        ],
    }


def _citacao(ph: str, pais: str, ano: str, valor: float, ind: str = "IT.NET.USER.ZS") -> dict:
    return {
        "placeholder": ph,
        "value": valor,
        "source_tool_call_id": "c1",
        "kind": "measured",
        "country_code": pais,
        "indicator_code": ind,
        "year": ano,
        "field": "value",
    }


def _state(texto: str, cited: list[dict], intents: list[dict] | None = None, **extra) -> dict:
    return {
        "raw_message": extra.pop("raw_message", "question"),
        "locale": "en",
        "rewritten": {"standalone_question": "question", "intents": intents or [{}]},
        "final_answer": texto,
        "cited_values": cited,
        "tool_call_results": extra.pop(
            "resultados",
            {
                "c1": _fetch(
                    "IT.NET.USER.ZS",
                    {
                        "EGY": {"2022": 72.0, "2023": 73.0, "2024": 74.6},
                        "MAR": {"2022": 88.0, "2023": 90.0, "2024": 91.2},
                    },
                )
            },
        ),
        "retrieved_chunks": [],
        "messages": [],
        **extra,
    }


@pytest.fixture(autouse=True)
def _v2_ligado(monkeypatch):
    monkeypatch.setenv("VERIFIER_V2_ENABLED", "true")


def test_correct_comparison_passes():
    s = _state(
        "In 2024, Egypt {v1}% and Morocco {v2}%.",
        [_citacao("v1", "EGY", "2024", 74.6), _citacao("v2", "MAR", "2024", 91.2)],
    )
    assert referencias.problemas(s) == []


def test_cited_country_missing_from_its_sentence_is_caught():
    s = _state(
        "In 2024, Egypt {v1}%; Morocco is higher.",
        [_citacao("v1", "MAR", "2024", 91.2)],
    )
    achados = referencias.pais_na_frase(s, s["final_answer"], s["cited_values"])
    assert achados and "MAR" in achados[0]


def test_swap_within_one_sentence_is_a_declared_blind_spot():
    s = _state(
        "In 2024, Egypt {v1}% and Morocco {v2}%.",
        [_citacao("v1", "MAR", "2024", 91.2), _citacao("v2", "EGY", "2024", 74.6)],
    )
    assert referencias.pais_na_frase(s, s["final_answer"], s["cited_values"]) == []


def test_not_latest_year_when_question_names_none():
    s = _state("Egypt: {v1}% in {v1:year}.", [_citacao("v1", "EGY", "2022", 72.0)])
    achados = referencias.ano_pedido(s, s["cited_values"])
    assert achados and "goes to 2024" in achados[0]


def test_year_outside_the_asked_years():
    s = _state(
        "Egypt: {v1}% in {v1:year}.",
        [_citacao("v1", "EGY", "2022", 72.0)],
        intents=[{"year_from": "2023", "year_to": "2023"}],
    )
    assert referencias.ano_pedido(s, s["cited_values"])


def test_selection_question_may_cite_any_year():
    s = _state(
        "The highest was in {v1:year}, {v1}%.",
        [_citacao("v1", "EGY", "2022", 72.0)],
        intents=[{"selection_criterion": "highest"}],
    )
    assert referencias.ano_pedido(s, s["cited_values"]) == []


def test_typed_year_no_citation_backs():
    s = _state("In 2023, Egypt {v1}%.", [_citacao("v1", "EGY", "2024", 74.6)])
    assert referencias.ano_na_frase(s, s["final_answer"], s["cited_values"])


def test_window_years_of_the_last_decade_come_from_the_data(monkeypatch):
    """A year of the window that has data may be written; one without data may not be
    written as if the value covered it (ADR 470)."""
    monkeypatch.setattr(referencias, "_ano_corrente", lambda: 2026)
    cit = {
        "placeholder": "v1",
        "value": 41.7,
        "kind": "computed",
        "year": "2024",
        "inputs": [{"year": str(a)} for a in range(2016, 2025)],
    }
    dados = _fetch("X", {"BRA": {str(a): 1.0 for a in range(2000, 2025)}})
    for texto, passa in (
        ("The last decade (2016–2024) averaged {v1}.", True),
        ("The last decade (2016–2025) averaged {v1}.", False),
        ("The last decade (2015–2024) averaged {v1}.", False),
    ):
        s = _state(texto, [cit], intents=[{"last_n_years": 10}], resultados={"c1": dados})
        assert (referencias.ano_na_frase(s, texto, [cit]) == []) is passa, texto


def test_typed_number_without_source_is_caught_and_sourced_one_passes():
    s = _state("Egypt {v1}%, Morocco 99.5%.", [_citacao("v1", "EGY", "2024", 74.6)])
    assert referencias.numero_a_mao(s, s["final_answer"])
    s = _state("Egypt {v1}%, Morocco 91.2%.", [_citacao("v1", "EGY", "2024", 74.6)])
    assert referencias.numero_a_mao(s, s["final_answer"]) == []


def test_off_switch_is_v1(monkeypatch):
    monkeypatch.setenv("VERIFIER_V2_ENABLED", "false")
    s = _state("In 2023, Egypt {v1}%.", [_citacao("v1", "EGY", "2022", 72.0)])
    assert referencias.problemas(s) == []


def test_refusal_message_names_the_problem():
    from src.agents import orchestrator

    s = _state("Egypt: {v1}% in {v1:year}.", [_citacao("v1", "EGY", "2022", 72.0)])
    s |= {
        "trace_id": "t",
        "messages": [
            {
                "role": "assistant",
                "tool_calls": [{"id": "s1", "function": {"name": "submit_final_answer"}}],
            }
        ],
    }
    novo = orchestrator.reference_retry(s)
    assert novo["reference_retry_done"] is True
    assert "goes to 2024" in novo["messages"][-1]["content"]
    assert novo["messages"][-1]["tool_call_id"] == "s1"


def test_a_decimal_or_an_indicator_unit_is_not_a_year():
    resultados = {
        "c1": {
            **_fetch("NY.GDP.PCAP.KD", {"EGY": {"2023": 4000.0, "2024": 4100.0}}),
            "indicator_name": "GDP per capita (constant 2015 US$)",
        }
    }
    s = _state(
        "Egypt's GDP per capita (constant 2015 US$) was {v1} in {v1:year}, about 2023.5 above.",
        [_citacao("v1", "EGY", "2024", 4100.0, ind="NY.GDP.PCAP.KD")],
        resultados=resultados,
    )
    assert referencias.ano_na_frase(s, s["final_answer"], s["cited_values"]) == []


def test_country_written_in_another_language_is_recognised():
    s = _state(
        "En 2024, l'Égypte {v1}% et le Maroc {v2}%.",
        [_citacao("v1", "EGY", "2024", 74.6), _citacao("v2", "MAR", "2024", 91.2)],
    )
    assert referencias.pais_na_frase(s, s["final_answer"], s["cited_values"]) == []


def test_country_after_the_value_is_normal_phrasing():
    s = _state(
        "{v1}% in Egypt and {v2}% in Morocco.",
        [_citacao("v1", "EGY", "2024", 74.6), _citacao("v2", "MAR", "2024", 91.2)],
    )
    assert referencias.pais_na_frase(s, s["final_answer"], s["cited_values"]) == []


# --- the years of a calculation (ADR 469) ------------------------------------

_FLORESTA = {
    "c1": _fetch("AG.LND.FRST.ZS", {"BRA": {str(a): 60.0 + a % 7 for a in range(2005, 2024)}})
}


def _inputs(*anos: int, pais: str = "BRA", ind: str = "AG.LND.FRST.ZS") -> list[dict]:
    return [
        {
            "source_tool_call_id": "c1",
            "country_code": pais,
            "indicator_code": ind,
            "year": str(a),
        }
        for a in anos
    ]


def _conta(*intents: dict, resultados: dict | None = None, **extra) -> dict:
    return _state("", [], list(intents), resultados=resultados or _FLORESTA, **extra)


DESDE_2010 = {"indicator": "forest area", "year_from": "2010"}
DE_2010_A_2020 = {"indicator": "forest area", "year_from": "2010", "year_to": "2020"}


@pytest.mark.parametrize(
    ("intent", "anos"),
    [
        (DESDE_2010, (2010, 2023)),
        (DE_2010_A_2020, (2010, 2020)),
        (DE_2010_A_2020, tuple(range(2010, 2021))),
        ({"indicator": "x", "last_n_years": 10}, tuple(range(2016, 2024))),
        ({"indicator": "x"}, (2011, 2019)),  # no window: any year may be meant
    ],
)
def test_a_calculation_over_the_years_asked_passes(intent, anos):
    assert referencias.anos_da_conta(_conta(intent), _inputs(*anos)) == []


@pytest.mark.parametrize(
    ("intent", "anos", "dito"),
    [
        (DESDE_2010, (2011, 2023), "2011"),
        (DESDE_2010, (2010, 2022), "2022"),
        (DE_2010_A_2020, (2009, 2020), "2009"),
        (DE_2010_A_2020, (2010, 2021), "2021"),
        (DE_2010_A_2020, tuple(a for a in range(2010, 2021) if a != 2015), "2015"),
        ({"indicator": "x", "last_n_years": 5}, (2010, 2023), "2010"),
        # Counted from today, not from the last year with data (ADR 470).
        ({"indicator": "x", "last_n_years": 10}, tuple(range(2014, 2024)), "2014"),
        # Inside the window, but the data goes on to 2023.
        ({"indicator": "x", "last_n_years": 10}, tuple(range(2016, 2022)), "2021"),
    ],
)
def test_a_calculation_over_other_years_is_caught(intent, anos, dito):
    achados = referencias.anos_da_conta(_conta(intent), _inputs(*anos))
    assert achados and dito in achados[0]


def test_a_year_named_in_the_question_is_always_allowed():
    s = _conta(DE_2010_A_2020, raw_message="From 2010 to 2015, and from 2015 to 2020?")
    assert referencias.anos_da_conta(s, _inputs(2010, 2015)) == []
    assert referencias.anos_da_conta(s, _inputs(2010, 2016)) != []


def test_a_ratio_ends_in_the_last_year_both_series_have():
    pib = _fetch("NY.GDP.MKTP.CD", {"BRA": {str(a): 1.0 for a in range(2005, 2023)}})
    s = _conta(DESDE_2010, resultados={**_FLORESTA, "c2": pib})
    assert referencias.anos_da_conta(s, _inputs(2010, 2022)) == []


def test_a_yearly_change_may_start_the_year_before_the_period():
    s = _conta({**DE_2010_A_2020, "selection_criterion": "max_decrease"})
    assert referencias.anos_da_conta(s, _inputs(*range(2009, 2021))) == []
    assert referencias.anos_da_conta(s, _inputs(*range(2008, 2021))) != []


def test_an_open_request_next_to_a_window_refuses_nothing():
    s = _conta(DESDE_2010, {"indicator": "population"})
    assert referencias.anos_da_conta(s, _inputs(2011, 2019)) == []


def test_the_citation_of_a_calculation_is_checked():
    citada = {"placeholder": "v1", "kind": "computed", "inputs": _inputs(2011, 2023)}
    s = {**_conta(DESDE_2010), "final_answer": "It fell {v1} points.", "cited_values": [citada]}
    assert any("2011" in p for p in referencias.problemas(s))
    citada["inputs"] = _inputs(2010, 2023)
    assert referencias.problemas(s) == []


def test_the_request_written_for_the_sandbox_is_checked():
    s = _conta(DESDE_2010)
    assert referencias.anos_do_pedido_de_conta(s, "Change from 2010 to 2023") == []
    assert "2011" in referencias.anos_do_pedido_de_conta(s, "Change from 2011 to 2023")[0]


def test_the_last_years_may_be_written_up_to_today():
    from datetime import UTC, datetime

    hoje = datetime.now(UTC).year
    s = _conta({"indicator": "x", "last_n_years": 5})
    assert referencias.anos_do_pedido_de_conta(s, f"Median from {hoje - 5} to {hoje - 1}") == []
    assert referencias.anos_do_pedido_de_conta(s, "Median from 2009 to 2023") != []


def test_the_sandbox_only_gets_the_years_asked():
    s = _conta(DE_2010_A_2020, raw_message="2010 to 2020, indexed to 2005")
    valores = referencias.so_os_anos_pedidos(s, _FLORESTA["c1"])["bundles"][0]["values"]
    assert sorted(valores) == ["2005", *(str(a) for a in range(2010, 2021))]
    assert len(_FLORESTA["c1"]["bundles"][0]["values"]) == 19  # the fetched data is kept


def test_everything_is_off_without_verifier_v2(monkeypatch):
    monkeypatch.setenv("VERIFIER_V2_ENABLED", "false")
    s = _conta(DESDE_2010)
    assert referencias.anos_da_conta(s, _inputs(2011, 2023)) == []
    assert referencias.anos_do_pedido_de_conta(s, "from 2011") == []
    assert referencias.so_os_anos_pedidos(s, _FLORESTA["c1"]) is _FLORESTA["c1"]


DE_2016_A_2023 = {"indicator": "forest area", "year_from": "2016", "year_to": "2023"}
ULTIMA_DECADA = {"indicator": "forest area", "last_n_years": 10}


def _serie(ultimo: int, *, vazios: tuple = (), ate: int | None = None, pais: str = "BRA") -> dict:
    """A fetch as the data tool returns it: years without a value come back empty, and
    first_year/last_year describe the full series even when the fetch stops at `ate`."""
    valores = {str(a): (None if a > ultimo or a in vazios else float(a)) for a in range(2005, 2026)}
    ficam = {a: v for a, v in valores.items() if ate is None or int(a) <= ate}
    f = _fetch("AG.LND.FRST.ZS", {pais: ficam})
    f["bundles"][0].update(first_year=2005, last_year=ultimo)
    return f


@pytest.fixture
def em_2026(monkeypatch):
    monkeypatch.setattr(referencias, "_ano_corrente", lambda: 2026)


@pytest.mark.parametrize(
    ("intent", "ultimo", "anos", "esperado"),
    [
        (DE_2016_A_2023, 2021, range(2016, 2022), ("2016–2021", "2022, 2023")),
        (DE_2016_A_2023, 2021, (2016, 2021), ("2016–2021", "2022, 2023")),
        (DE_2016_A_2023, 2023, range(2016, 2024), None),
        (ULTIMA_DECADA, 2021, range(2016, 2022), ("2016–2021", "2022–2025")),
        (ULTIMA_DECADA, 2025, range(2016, 2026), None),
        ({"indicator": "x"}, 2021, range(2016, 2022), None),
    ],
)
def test_the_period_covered_comes_from_the_data(em_2026, intent, ultimo, anos, esperado):
    s = _conta(intent, resultados={"c1": _serie(ultimo)})
    assert referencias.periodo_coberto(s, _inputs(*anos)) == esperado
    assert referencias.anos_da_conta(s, _inputs(*anos)) == []


def test_a_gap_in_the_middle_is_missing_from_an_average_but_not_from_a_change(em_2026):
    s = _conta(DE_2016_A_2023, resultados={"c1": _serie(2023, vazios=(2019,))})
    media = [a for a in range(2016, 2024) if a != 2019]
    assert referencias.periodo_coberto(s, _inputs(*media)) == ("2016–2023", "2019")
    assert referencias.periodo_coberto(s, _inputs(2016, 2023)) is None


@pytest.mark.parametrize("intent", [DE_2016_A_2023, ULTIMA_DECADA])
def test_a_fetch_cut_short_is_not_the_end_of_the_data(em_2026, intent):
    """The model fetched up to 2021, but the data tool says the series goes to 2023."""
    s = _conta(intent, resultados={"c1": _serie(2023, ate=2021)})
    assert "2021" in referencias.anos_da_conta(s, _inputs(*range(2016, 2022)))[0]
    achado = referencias.periodo_coberto(s, _inputs(*range(2016, 2022)))
    assert achado is None or "2022" not in achado[1]


def test_the_refusal_says_which_years_to_write(em_2026):
    s = _conta(ULTIMA_DECADA, resultados={"c1": _serie(2023)})
    dito = referencias.anos_do_pedido_de_conta(s, "Change over the last decade, 2013 to 2023")[0]
    assert "2016–2023" in dito


def test_saying_which_years_have_no_data_next_to_the_value_passes(em_2026):
    s = _conta(DE_2016_A_2023, resultados={"c1": _serie(2020)})
    c = {"placeholder": "v1", "kind": "computed", "inputs": _inputs(*range(2016, 2021))}
    assert referencias.ano_na_frase(s, "It was {v1} (no data for 2021–2023).", [c]) == []
    assert referencias.ano_na_frase(s, "It was {v1} (2015–2020).", [c]) != []


def test_the_latest_value_may_be_cited_when_the_window_has_no_data(em_2026):
    s = _conta(ULTIMA_DECADA, resultados={"c1": _serie(2012)})
    c = {**_inputs(2012)[0], "placeholder": "v1", "kind": "measured"}
    assert referencias.ano_pedido(s, [c]) == []
    s = _conta(ULTIMA_DECADA, resultados={"c1": _serie(2023)})
    assert referencias.ano_pedido(s, [c]) != []


def test_production_refuses_no_calculation_for_its_years(monkeypatch):
    """Only C3 checks the years: with the number verification off, as in production,
    nothing is refused and the sandbox gets the data as fetched (ADR 470)."""
    monkeypatch.setattr(verifier, "_verify_enabled", False)
    s = _conta(DESDE_2010)
    assert referencias.anos_da_conta(s, _inputs(2011, 2023)) == []
    assert referencias.anos_do_pedido_de_conta(s, "from 2011") == []
    assert referencias.so_os_anos_pedidos(s, _FLORESTA["c1"]) is _FLORESTA["c1"]

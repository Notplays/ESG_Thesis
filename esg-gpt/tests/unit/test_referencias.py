"""Verifier v2 (src/agents/referencias.py): wrong-but-valid addresses are caught,
right answers pass."""

import pytest

from src.agents import referencias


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


def test_window_year_of_the_last_decade_is_allowed():
    cit = {
        "placeholder": "v1",
        "value": 41.7,
        "kind": "computed",
        "year": "2024",
        "inputs": [{"year": str(a)} for a in range(2016, 2025)],
    }
    s = _state("The last decade (2015–2024) averaged {v1}.", [cit], intents=[{"last_n_years": 10}])
    assert referencias.ano_na_frase(s, s["final_answer"], s["cited_values"]) == []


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

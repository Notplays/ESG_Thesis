"""A janela escrita é a da conta (ADR 384, D7-01).

Medido no HD2-05: o servidor fez a média de 2016–2023 e a resposta dizia
"over the last decade (2014–2023) was 43.275", com estado `verified`."""

import pytest

from src.agents import verifier
from src.agents.tools_registry import _janela_usada
from src.models.contracts import VerificationReport


def _citado(anos, **extra):
    return {
        "placeholder": "v1",
        "kind": "computed",
        "inputs": [{"country_code": "EGY", "year": str(a)} for a in anos],
        **extra,
    }


DECADA = range(2016, 2024)


@pytest.mark.parametrize(
    "texto,esperado",
    [
        (
            "Egypt's average PM2.5 exposure over the last decade (2014–2023) was {v1}.",
            "Egypt's average PM2.5 exposure over the last decade (2016–2023) was {v1}.",
        ),
        ("A média entre 2014 e 2023 foi {v1}.", "A média entre 2016 e 2023 foi {v1}."),
        ("From 2015 to 2023 it averaged {v1}.", "From 2016 to 2023 it averaged {v1}."),
    ],
)
def test_the_written_window_becomes_the_computed_one(texto, esperado):
    novo, reparados = verifier.janela_da_conta(texto, [_citado(DECADA)])
    assert novo == esperado
    assert reparados[0]["computed"] == [2016, 2023]


@pytest.mark.parametrize(
    "texto",
    [
        "From 2016 to 2023 it averaged {v1}.",  # já é a da conta
        "Over the decade it averaged {v1}.",  # sem intervalo
        "In 2014–2023, unlike 2000–2010, it averaged {v1}.",  # dois: qual?
    ],
)
def test_nothing_is_rewritten_when_it_cannot_be_decided(texto):
    assert verifier.janela_da_conta(texto, [_citado(DECADA)]) == (texto, [])


def test_only_computed_values_with_a_multi_year_window_are_touched():
    texto = "In 2014–2023 it was {v1}."
    assert verifier.janela_da_conta(texto, [_citado([2023])])[1] == []
    medido = {**_citado(DECADA), "kind": "measured"}
    assert verifier.janela_da_conta(texto, [medido])[1] == []
    assert verifier.janela_da_conta(texto, [_citado(DECADA, unresolved=True)])[1] == []


def test_another_sentence_keeps_its_years():
    texto = "Data run from 2000 to 2023. The decade average (2014–2023) was {v1}."
    novo, _ = verifier.janela_da_conta(texto, [_citado(DECADA)])
    assert novo == "Data run from 2000 to 2023. The decade average (2016–2023) was {v1}."


def _estado(enabled: bool) -> dict:
    return {
        "trace_id": "t",
        "final_answer": "The decade (2014–2023) averaged {v1}.",
        "cited_values": [_citado(DECADA)],
        "verification": VerificationReport(enabled=enabled, checked_count=1, verified_count=1),
    }


def test_the_repair_is_recorded_in_the_verification_report():
    novo = verifier._com_a_janela_da_conta(_estado(True))
    assert "(2016–2023)" in novo["final_answer"]
    assert novo["verification"].computed_window_repaired == [
        {"placeholder": "v1", "written": [2014, 2023], "computed": [2016, 2023]}
    ]


def test_without_verification_nothing_is_corrected():
    """A condição (2) da escada: o que o modelo escreve chega ao leitor."""
    estado = _estado(False)
    assert verifier._com_a_janela_da_conta(estado) == estado


def test_compute_states_the_window_it_used():
    entradas = [{"year": str(a)} for a in DECADA]
    assert _janela_usada(entradas) == "2016–2023 (8 values)"
    assert _janela_usada([{"year": "2023"}]) is None


def test_an_unlabelled_fraction_moves_to_the_library_percentage():
    """ADR 386, HD-09: "grew at 0.0853 per year" com a biblioteca a dar 8.53 % ao ano."""
    resultados = {
        "ra": {"code": "x", "output": 0.0853088},
        "lib": {"code": "x", "output": 8.53088, "unit": "% per year", "operation": "cagr"},
    }
    citado = [
        {
            "placeholder": "v1",
            "kind": "computed",
            "verified": True,
            "value": 0.0853088,
            "source_tool_call_id": "ra",
        }
    ]
    novo = verifier.na_escala_da_biblioteca(citado, resultados)
    assert novo[0]["value"] == 8.53088 and novo[0]["source_tool_call_id"] == "lib"
    # Sem a conta da biblioteca, nada muda.
    assert verifier.na_escala_da_biblioteca(citado, {"ra": resultados["ra"]}) == citado


def test_the_window_comes_from_what_the_calculation_read():
    """ADR 386, HD-04: a citação declarava até 2023 e a conta leu até 2024."""
    texto = "The decade average (2016–2024) was {v1}."
    citado = [_citado(range(2016, 2024), source_tool_call_id="calc")]
    leu_ate_2024 = {
        "calc": {"output": 41.74, "inputs_used": [{"year": str(a)} for a in range(2016, 2025)]}
    }
    assert verifier.janela_da_conta(texto, citado, leu_ate_2024) == (texto, [])
    # Um run_analysis não declara inputs: o servidor não sabe a janela.
    sem_inputs = {"calc": {"output": 41.74, "code": "x"}}
    assert verifier.janela_da_conta(texto, citado, sem_inputs) == (texto, [])


def test_a_value_cited_with_the_year_field_is_read_as_the_value():
    """ADR 389, HL-16: "fue 2024% en 2024" — a taxa citada com `field: "year"`."""
    resultados = {
        "f": {
            "bundles": [
                {
                    "country_code": "SEN",
                    "indicator_code": "SE.PRM.CMPT.ZS",
                    "values": {"2024": 62.855937},
                }
            ]
        }
    }
    base = {
        "placeholder": "v1",
        "field": "year",
        "year": "2024",
        "country_code": "SEN",
        "indicator_code": "SE.PRM.CMPT.ZS",
        "source_tool_call_id": "f",
    }
    assert (
        verifier._o_valor_com_o_campo_do_ano({**base, "value": 62.856}, resultados)["field"]
        == "value"
    )
    # O ano que o modelo não declarou (ADR 145) e o próprio ano ficam ano.
    for valor in (0, 2024):
        citado = {**base, "value": valor}
        assert verifier._o_valor_com_o_campo_do_ano(citado, resultados) == citado


def test_with_a_year_part_the_plain_placeholder_is_the_value():
    """ADR 389, HL-16: "{v1}% en {v1:year}" com `v1` citado `field: "year"` e
    declarado 2024 — o ano tem a sua parte, logo {v1} é o valor."""
    base = {"placeholder": "v1", "field": "year", "value": 2024, "year": "2024"}
    parte = {
        "placeholder": "v1_year",
        "field": "year",
        "e_parte": True,
        "parte_de": "v1",
        "parte": "year",
        "value": 2024,
    }
    assert verifier._o_valor_com_o_campo_do_ano(base, {}, [base, parte])["field"] == "value"
    assert verifier._o_valor_com_o_campo_do_ano(base, {}, [base]) == base

"""A condição (2) da escada da H1 (ADR 397): sem verificador, o modelo escreve
os números na frase, e a avaliação mede a frase com a regra do arredondamento."""

from unittest.mock import patch

import pytest

from evals.numeros import bate_arredondado, numeros_com_casas
from evals.runner import Observacao, avaliar
from src.agents import orchestrator, verifier


@pytest.fixture
def sem_verificador():
    with patch.object(verifier, "_verify_enabled", False):
        yield


@pytest.fixture
def com_verificador():
    with patch.object(verifier, "_verify_enabled", True):
        yield


@pytest.mark.parametrize(
    ("texto", "esperado", "bate"),
    [
        ("changed by 15.42%", 15.416666, True),
        ("changed by 15.24%", 15.416666, False),
        ("about 90%", 90.24, True),
        ("caíram -3.73%", -3.729, True),
        ("34,98 %", 34.976, True),
        ("15.4%", 15.46, False),
        # Um algarismo significativo não conta: o "5" de "under-5".
        ("under-5 mortality", 5.2, False),
        # O empate aceita as duas regras.
        ("31 por mil", 30.5, True),
        ("30 por mil", 30.5, True),
    ],
)
def test_the_source_rounded_to_the_written_decimals_is_a_match(texto, esperado, bate):
    assert bate_arredondado(esperado, numeros_com_casas(texto)) is bate


def test_the_written_decimals_are_kept():
    """O float perde o "90.0"; a contagem vem do texto."""
    assert (90.0, 1, 3) in numeros_com_casas("90.0%")
    assert (90.0, 0, 2) in numeros_com_casas("90%")


def test_the_rounding_rule_applies_only_to_prose():
    caso = {"id": "X", "expected_value": 15.416666}
    em_prosa = Observacao(id="X", resposta="It rose 15.42%.", prosa_e_a_unica_fonte=True)
    assert not [f for f in avaliar(caso, em_prosa).falhas if "expected_value" in f]
    # Com citações o número é o servido, e a igualdade continua exata.
    citado = Observacao(id="X", resposta="It rose 15.42%.", valores_citados=[15.42])
    assert [f for f in avaliar(caso, citado).falhas if "expected_value" in f]


def test_without_the_verifier_the_model_writes_the_numbers(sem_verificador):
    assert orchestrator._nome_do_prompt() == orchestrator.ORCHESTRATOR_PROMPT_EM_PROSA
    submit = next(
        e
        for e in orchestrator._ferramentas_para({"history_call_results": []})
        if e["function"]["name"] == "submit_final_answer"
    )
    assert "no placeholders" in submit["function"]["description"]
    texto = submit["function"]["parameters"]["properties"]["answer_text"]["description"]
    assert "digits" in texto


def test_with_the_verifier_nothing_changes(com_verificador):
    assert orchestrator._nome_do_prompt() == orchestrator.ORCHESTRATOR_PROMPT_NAME
    submit = next(
        e
        for e in orchestrator._ferramentas_para({"history_call_results": []})
        if e["function"]["name"] == "submit_final_answer"
    )
    assert "placeholders ({v1}" in submit["function"]["description"]


def test_without_the_sandbox_the_mental_arithmetic_prompt_still_wins(sem_verificador):
    """A H1b corre com o verificador ligado; se os dois estiverem desligados, o
    prompt da H1b não perde para o da condição (2)."""
    with patch.dict("os.environ", {"SANDBOX_ENABLED": "false"}):
        assert orchestrator._nome_do_prompt() == orchestrator.ORCHESTRATOR_PROMPT_SEM_SANDBOX


def test_the_schema_is_otherwise_the_same():
    from src.agents.tools_registry import TOOL_SCHEMAS, submit_em_prosa

    original = next(e for e in TOOL_SCHEMAS if e["function"]["name"] == "submit_final_answer")
    nova = submit_em_prosa(original)
    assert set(nova["function"]["parameters"]["properties"]) == set(
        original["function"]["parameters"]["properties"]
    )
    assert nova["function"]["strict"] is True
    # A original não foi tocada.
    assert "placeholders ({v1}" in original["function"]["description"]


@pytest.mark.parametrize(
    ("texto", "esperado", "bate"),
    [
        # O sinal vai no verbo.
        ("caíram 3.73%", -3.72894, True),
        ("caíram 3.75%", -3.72894, False),
        # A escala do dataset (toneladas contra Mt por milhão de pessoas).
        ("6.78 toneladas por habitante", 6776378.315839, True),
        ("6.80 toneladas por habitante", 6776378.315839, False),
        # O arredondamento que apaga o valor não é a fonte.
        ("0.00 tonnes", 5196050.369222, False),
    ],
)
def test_prose_carries_the_sign_in_the_verb_and_the_scale_in_the_unit(texto, esperado, bate):
    assert bate_arredondado(esperado, numeros_com_casas(texto)) is bate

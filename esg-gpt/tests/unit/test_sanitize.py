"""`sanitize` — a limpeza dos argumentos do modelo, na fronteira.

Duas funções e duas razões diferentes: o `without_nuls` tira o único carácter
que o Postgres recusa (ADR 182), o `without_nulls` tira as chaves nulas que o
strict mode obriga o modelo a escrever (ADR 221).
"""

import pytest

from src.models import sanitize


def test_an_explicit_null_argument_is_the_same_as_an_absent_one():
    """O strict mode faz o modelo escrever `null` onde antes omitia a chave
    (ADR 221). Sem esta limpeza, `arguments.get("exclude_country_codes", [])`
    devolvia `None` em vez de `[]` — sete sítios no código quebravam."""
    argumentos = {"indicator_code": "AG.LND.FRST.ZS", "year": None, "country_codes": ["PRT"]}

    assert sanitize.without_nulls(argumentos) == {
        "indicator_code": "AG.LND.FRST.ZS",
        "country_codes": ["PRT"],
    }


def test_a_null_inside_a_list_is_an_element_and_stays():
    """Descartá-lo mudaria o comprimento de algo que o modelo escreveu."""
    assert sanitize.without_nulls({"values": [1.0, None, 3.0]}) == {"values": [1.0, None, 3.0]}


def test_nulls_are_stripped_at_every_depth():
    entrada = {"cited_values": [{"placeholder": "v1", "value": 4.2, "field": None}]}

    assert sanitize.without_nulls(entrada) == {
        "cited_values": [{"placeholder": "v1", "value": 4.2}]
    }


def test_the_literal_string_null_is_an_absence_too():
    """O strict mode (ADR 221) pôs todos os campos em `required`, e a ausência
    passou a exprimir-se por `null` — mas o modelo escreve às vezes a STRING.

    Medido em uso real (ADR 243): uma citação com `"year": "null"` endereçava
    `values["null"]`, não resolvia, e a resposta saiu com TRÊS lacunas apesar de
    oito buscas bem sucedidas."""
    citada = {"placeholder": "v1", "value": 4.2, "year": "null", "country_code": "JPN"}

    assert sanitize.without_nulls(citada) == {
        "placeholder": "v1",
        "value": 4.2,
        "country_code": "JPN",
    }


@pytest.mark.parametrize("escrito", ["null", "NULL", " none ", "N/A", "undefined", ""])
def test_every_way_the_model_writes_nothing(escrito):
    assert sanitize.without_nulls({"year": escrito, "value": 1.0}) == {"value": 1.0}


def test_a_real_value_that_merely_contains_null_survives():
    """Só o valor INTEIRO conta: uma frase que fala de nulos não é uma ausência."""
    entrada = {"answer_text": "O valor é null para 2023 nesta série."}

    assert sanitize.without_nulls(entrada) == entrada

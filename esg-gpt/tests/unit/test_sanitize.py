"""`sanitize` — a limpeza dos argumentos do modelo, na fronteira.

Duas funções e duas razões diferentes: o `without_nuls` tira o único carácter
que o Postgres recusa (ADR 182), o `without_nulls` tira as chaves nulas que o
strict mode obriga o modelo a escrever (ADR 221).
"""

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

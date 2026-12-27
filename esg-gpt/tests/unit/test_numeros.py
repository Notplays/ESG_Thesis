"""Which written numbers have a source (ADR 397, 443, 458)."""

from src.tools import numeros

# --- uma conta de cabeça não tem fonte (ADR 458, retira a ADR 443) -----------


def test_a_difference_worked_out_in_the_head_has_no_source():
    """Uso real: China 21.8764 → 18.7507, "a decrease of 3.13". O servidor já não
    adivinha que 3.13 é uma conta: o número volta ao modelo, que o tira de uma
    ferramenta."""
    resposta = "In 2000 it was 21.88 and in 2021 it was 18.75, a decrease of 3.13."
    assert numeros.valores_sem_fonte(resposta, [21.8764, 18.7507]) == [3.13]
    assert not hasattr(numeros, "contas_entre_os_escritos")


def test_a_hundred_percent_is_a_value_not_a_unit_constant():
    """ADR 443: "100.00%" contava zero números e a resposta saía sem valores."""
    r = "Portugal's access to electricity was 100.00% of the population in 2022."
    assert numeros.quantos_numeros_afirmados(r) == 1
    assert numeros.valores_sem_fonte(r, [100.0]) == []
    assert numeros.quantos_numeros_afirmados("It reached 100% in 2020.") == 1


def test_unit_constants_still_do_not_count():
    assert numeros.quantos_numeros_afirmados("computed as (b - a) / a × 100") == 0
    assert numeros.quantos_numeros_afirmados("deaths per 1.000 inhabitants") == 0
    assert numeros.quantos_numeros_afirmados("deaths per 100,000 people") == 0

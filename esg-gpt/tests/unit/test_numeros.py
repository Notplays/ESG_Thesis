"""As contas que dão fonte a um número escrito (ADR 443)."""

from src.tools import numeros

# --- contas entre números escritos (ADR 443) ----------------------------------


def test_a_difference_worked_out_in_the_head_has_a_source():
    """Uso real: China 21.8764 → 18.7507, "a decrease of 3.13"."""
    resposta = "In 2000 it was 21.88 and in 2021 it was 18.75, a decrease of 3.13."
    fontes = [21.8764, 18.7507]
    assert numeros.valores_sem_fonte(resposta, fontes) == [3.13]
    derivados = numeros.contas_entre_os_escritos(resposta, fontes)
    assert numeros.valores_sem_fonte(resposta, [*fontes, *derivados]) == []


def test_a_percentage_change_between_written_numbers_has_a_source():
    resposta = "From 50.0 to 60.0, an increase of 20%."
    derivados = numeros.contas_entre_os_escritos(resposta, [50.0, 60.0])
    assert numeros.valores_sem_fonte(resposta, [50.0, 60.0, *derivados]) == []


def test_a_number_no_sum_or_ratio_explains_stays_without_a_source():
    resposta = "From 21.88 to 18.75, a decrease of 7.4."
    fontes = [21.8764, 18.7507]
    derivados = numeros.contas_entre_os_escritos(resposta, fontes)
    assert numeros.valores_sem_fonte(resposta, [*fontes, *derivados]) == [7.4]


def test_numbers_without_a_source_are_never_operands():
    """Só contas entre números que JÁ têm fonte: um inventado não legitima outro."""
    assert numeros.contas_entre_os_escritos("It was 40.1 and 2.5, so 42.6.", [40.1]) == []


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

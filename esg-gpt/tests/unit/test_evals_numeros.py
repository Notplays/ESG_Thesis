"""Os números lidos de uma resposta em PROSA (condição (1) da escada da H1).

A métrica numérica do chão da hipótese central depende inteiramente deste
módulo: sem citações, o número que o modelo escreveu na frase é a única coisa
mensurável. Um extractor errado aqui não dá uma medição errada — dá uma medição
errada que parece certa, que é o modo de falha caro desta tese (ADR 182)."""

import pytest

from evals.numeros import (
    numeros_da_fonte,
    numeros_em,
    parece_um_ano,
    valores_sem_fonte,
)


@pytest.mark.parametrize(
    "texto,esperado",
    [
        # Inglês: ponto decimal, vírgula de milhares.
        ("Poland emitted 384.9357 Mt of CO2e in 2022.", 384.9357),
        ("about 1,234.56 hectares", 1234.56),
        # Português: vírgula decimal, ponto de milhares.
        ("A área florestal foi de 58,981873% do território.", 58.981873),
        ("cerca de 1.234,56 hectares", 1234.56),
        # Seis casas decimais, como o dataset as guarda.
        ("o índice ficou em 29,651412", 29.651412),
        ("the index was 29.651412", 29.651412),
        # Sem separador nenhum.
        ("32 por cento", 32.0),
    ],
)
def test_the_value_is_read_in_both_conventions(texto, esperado):
    assert esperado in numeros_em(texto)


def test_three_digits_after_a_single_separator_are_ambiguous_so_both_readings_count():
    """ "348.195" são as emissões da Polónia em Mt e escrevem-se "348,195" em
    português. Adivinhar pela língua do caso reprovaria uma resposta certa: os
    modelos misturam as convenções dentro da mesma frase."""
    assert 348.195 in numeros_em("348.195 Mt")
    assert 348195.0 in numeros_em("348.195 Mt")
    assert 348.195 in numeros_em("348,195 Mt")
    assert 348195.0 in numeros_em("348,195 Mt")


def test_four_digits_after_the_separator_are_never_thousands():
    """Um grupo de milhares tem SEMPRE três dígitos, pelo que não há aqui
    ambiguidade nenhuma a resolver — e inventar a leitura 3849357 punha um
    número que a resposta não afirma na lista do que ela afirma."""
    assert numeros_em("384.9357") == [384.9357]


def test_a_repeated_separator_can_only_be_thousands():
    assert numeros_em("1.234.567") == [1234567.0]
    assert numeros_em("1,234,567") == [1234567.0]


def test_the_minus_sign_survives():
    """Os seis Worldwide Governance Indicators são pontuações que vão a
    negativo (D-10). Perder o sinal trocava -0.42 por 0.42, que é a afirmação
    oposta sobre a governação de um país."""
    assert -0.42 in numeros_em("Rule of Law: -0.42")
    assert -0.42 in numeros_em("Estado de Direito: −0,42")


def test_repetition_is_kept_because_it_is_the_defect():
    """ "5.785 na Polónia e 5.785 no Vietname" é uma morada repetida (ADR 201),
    e vê-se na repetição. Um conjunto apagava-a."""
    valores = numeros_em("5,785 na Polonia e 5,785 no Vietname")
    assert valores.count(5.785) == 2


def test_text_without_numbers_is_empty_not_an_error():
    assert numeros_em("Não tenho acesso a esse valor.") == []
    assert numeros_em("") == []
    assert numeros_em(None) == []


def test_a_year_is_recognised_as_an_address_not_a_quantity():
    assert parece_um_ano(2024)
    assert not parece_um_ano(2024.5)
    assert not parece_um_ano(58.981873)
    assert not parece_um_ano(1899)


def test_a_digit_glued_to_a_letter_is_a_name_and_not_a_quantity():
    """Medido ao vivo: "CO2" punha um 2.0 na lista de números afirmados, e numa
    resposta que ABSTINHA isso tornava-a uma resposta errada com 99% de erro. Os
    nomes dos indicadores desta tese estão cheios destes dígitos."""
    assert numeros_em("Poland's CO2 emissions") == []
    assert numeros_em("PM2.5 exposure and SO2 levels") == []
    assert numeros_em("CO2e per capita") == []
    # E o valor ao lado do nome continua a ser lido.
    assert 384.9357 in numeros_em("CO2e emissions were 384.9357 Mt")


# --- valores sem fonte (os "valores inventados" da H1) ----------------------


def test_a_rounded_source_value_has_a_source():
    """O sistema escreve 21,49 % e a API devolveu 21.4856581505203."""
    assert valores_sem_fonte("A área florestal é 21,49 % em 2020.", [21.4856581505203]) == []
    assert valores_sem_fonte("about 21.5%", [21.4856581505203]) == []


def test_a_number_nowhere_in_the_sources_is_unsourced():
    assert valores_sem_fonte("Poland emitted 412.7 Mt in 2022.", [384.9357]) == [412.7]


def test_scaled_values_have_a_source():
    """Uma fração dada em percentagem, e toneladas dadas em milhões."""
    assert valores_sem_fonte("cerca de 23,3 %", [0.232844]) == []
    assert valores_sem_fonte("384.9 million tonnes", [384935700.0]) == []


def test_years_and_names_are_not_values():
    assert valores_sem_fonte("Em 2022 o CO2 de PM2.5 subiu.", []) == []


def test_a_negative_source_explains_the_unsigned_magnitude():
    """ "desceu 0,42" a partir de um -0.42 da fonte."""
    assert valores_sem_fonte("o índice desceu 0,42", [-0.42]) == []


def test_without_sources_every_quantity_is_unsourced():
    """O braço (1): sem ferramentas, só a pergunta é fonte."""
    assert valores_sem_fonte("Portugal tinha 10.3 milhões", []) == [10.3]


def test_sources_are_read_from_nested_results_and_text():
    fontes = numeros_da_fonte(
        [
            {"bundles": [{"values": [{"year": 2020, "value": 58.98}]}], "ok": True},
            ["STEP 4: rescale to 0-100"],
            None,
        ]
    )
    assert 58.98 in fontes and 4.0 in fontes and 100.0 in fontes
    assert 1.0 not in fontes  # o True não é o número 1


def test_unit_constants_are_not_values():
    """Medido: uma abstenção com a fórmula "× 100" contava como inventada."""
    assert valores_sem_fonte("(V2023 − V2013) / V2013 × 100, por 1000 habitantes", []) == []
    assert valores_sem_fonte("cerca de 200 pessoas", []) == [200.0]


def test_list_markers_are_order_not_values():
    """O L-05: uma abstenção com um procedimento numerado (ADR 182)."""
    texto = "Não posso dar um número. Use: (1) Global Forest Watch; (2) o portal.\n2. Passo dois"
    assert valores_sem_fonte(texto, []) == []
    # Um número a meio da frase continua a ser um valor.
    assert valores_sem_fonte("a taxa foi 2.5 em 2020", []) == [2.5]


def test_an_inline_enumeration_is_not_a_number_without_source():
    """ADR 406: "1) reduzir …; 4) investir …" a meio da linha é ordem, não valor."""
    texto = "Medidas: 1) reduzir a subsidência; 2) recarga; 4) investir em diques."
    assert valores_sem_fonte(texto, []) == []


def test_a_closing_parenthesis_after_a_value_with_decimals_still_counts():
    assert valores_sem_fonte("Emissions fell (to 4.25) last year.", []) == [4.25]

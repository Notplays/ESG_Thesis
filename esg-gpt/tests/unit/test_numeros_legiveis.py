"""Números grandes escritos pelo servidor (ADR 456) e a régua da prosa que os confere."""

import pytest

from src.agents import verifier
from src.i18n.catalog import SUPPORTED_LOCALES
from src.i18n.numeros import com_numeros_legiveis, legivel
from src.tools import numeros


def test_portugues_europeu_e_ingles() -> None:
    assert legivel(92833570213.06, "pt") == "92,83 mil milhões"
    assert legivel(118365995, "en") == "118.37 million"


def test_escala_que_nao_e_potencia_de_mil_recai_no_ingles() -> None:
    # 亿 é 10^8: a régua da prosa não o reconhece.
    assert legivel(118365995, "zh") == "118.37 million"


@pytest.mark.parametrize("locale", sorted(SUPPORTED_LOCALES))
def test_a_regua_da_prosa_explica_a_forma_escrita_em_todas_as_linguas(locale: str) -> None:
    for valor in (92833570213.06, 118365995, -2.5e6, 1.4e12):
        assert numeros.valores_sem_fonte(legivel(valor, locale), [valor]) == []


def test_so_numeros_grandes_mudam_e_anos_ficam() -> None:
    conteudo = {"values": {"2025": 92833570213.06, "2024": 0.5}, "ok": True, "year": 2025}
    novo, mudou = com_numeros_legiveis(conteudo, "en")
    assert mudou
    assert novo == {"values": {"2025": "92.83 billion", "2024": 0.5}, "ok": True, "year": 2025}


def test_o_verificador_aceita_a_forma_certa_e_apanha_a_errada() -> None:
    fonte = {"c1": {"values": {"2025": 92833570213.06}}}
    certo = {"tool_call_results": fonte, "final_answer": "GDP was 92.83 billion US$."}
    errado = {"tool_call_results": fonte, "final_answer": "GDP was 93.83 billion US$."}
    assert verifier._conferir_a_prosa(certo, checked_count=0).prose_unsourced == []
    assert verifier._conferir_a_prosa(errado, checked_count=0).prose_unsourced == [93.83]


def test_a_unidade_do_nome_vai_com_o_numero() -> None:
    conteudo = {
        "indicator_name": "GDP (current US$)",
        "bundles": [{"country_code": "COD", "values": {"2025": 92833570213.06}}],
    }
    novo, _ = com_numeros_legiveis(conteudo, "pt")
    assert novo["bundles"][0]["values"]["2025"] == "92,83 mil milhões (current US$)"


def test_nomes_por_codigo_e_nome_sem_unidade() -> None:
    conteudo = {
        "indicator_names": {
            "NY.GDP.MKTP.CD": "GDP (current US$)",
            "SP.POP.TOTL": "Population, total",
        },
        "values": {"NY.GDP.MKTP.CD": {"value": 2.5e9}, "SP.POP.TOTL": {"value": 118365995}},
    }
    novo, _ = com_numeros_legiveis(conteudo, "en")
    assert novo["values"]["NY.GDP.MKTP.CD"]["value"] == "2.5 billion (current US$)"
    assert novo["values"]["SP.POP.TOTL"]["value"] == "118.37 million"


def test_a_unidade_do_calculo_ganha_ao_nome() -> None:
    conteudo = {"indicator_name": "GDP (current US$)", "output": 2.5e6, "unit": "US$ per tonne"}
    novo, _ = com_numeros_legiveis(conteudo, "en")
    assert novo["output"] == "2.5 million (US$ per tonne)"

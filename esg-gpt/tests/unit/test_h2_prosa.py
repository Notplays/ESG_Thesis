"""The prose arm of H2a: defects applied to the served text, checked by the prose rule."""

import importlib.util
from pathlib import Path

from evals import numeros

_spec = importlib.util.spec_from_file_location(
    "h2_prosa", Path(__file__).parents[2] / "evals" / "h2_prosa.py"
)
hp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hp)

RESULTADOS = {
    "f1": {
        "bundles": [
            {
                "indicator_code": "EG.ELC",
                "country_code": "AGO",
                "values": {"2021": 47.0, "2022": 48.5},
            },
            {"indicator_code": "EG.ELC", "country_code": "MOZ", "values": {"2022": 33.2}},
        ]
    }
}
TEXTO = "Access to electricity in Angola was 48.5% in 2022."
CITADOS = [
    {
        "placeholder": "v1",
        "value": 48.5,
        "kind": "measured",
        "source_tool_call_id": "f1",
        "country_code": "AGO",
        "indicator_code": "EG.ELC",
        "year": "2022",
        "field": "value",
    }
]


def _por_nome() -> dict[str, str]:
    return {nome: texto for nome, texto, _ in hp.variantes(TEXTO, CITADOS, RESULTADOS)}


def test_localizar_skips_the_year_and_matches_written_decimals() -> None:
    m = hp.localizar("In 2022 it was 48.52%.", 48.5213)
    assert m is not None and m.group(0) == "48.52"
    assert hp.localizar("In 2022 it was 50%.", 48.5) is None


def test_formatar_keeps_decimals_and_thousands_separators() -> None:
    assert hp._formatar(1234.567, "1,000.0") == "1,234.6"
    assert hp._formatar(53.35, "48") == "53"


def test_variants_change_one_number_or_one_year() -> None:
    v = _por_nome()
    assert v["D3_valor_declarado_diferente"] == TEXTO.replace("48.5", "53.4")
    assert v["D4_ano_errado_morada_valida"] == TEXTO.replace("48.5", "47.0")
    assert v["D5_pais_errado_morada_valida"] == TEXTO.replace("48.5", "33.2")
    assert v["D7_ano_errado_na_frase"] == TEXTO.replace("2022", "2021")
    assert "D9_indicador_errado_morada_valida" not in v


def test_prose_rule_catches_value_but_not_reference() -> None:
    fontes = numeros.numeros_da_fonte(RESULTADOS)
    v = _por_nome()
    assert numeros.valores_sem_fonte(TEXTO, fontes) == []
    assert numeros.valores_sem_fonte(v["D3_valor_declarado_diferente"], fontes)
    for nome in (
        "D4_ano_errado_morada_valida",
        "D5_pais_errado_morada_valida",
        "D7_ano_errado_na_frase",
    ):
        assert numeros.valores_sem_fonte(v[nome], fontes) == [], nome

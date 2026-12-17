"""The H2a defect generators: each injects exactly one defect, or none when the
submission has no place for it."""

from evals import h2_defeitos as h2

RESULTADOS = {
    "f1": {
        "bundles": [
            {
                "indicator_code": "EG.ELC",
                "country_code": "AGO",
                "values": {"2021": 47.0, "2022": 48.5},
            },
            {"indicator_code": "EG.ELC", "country_code": "MOZ", "values": {"2022": 33.2}},
            {"indicator_code": "SP.POP", "country_code": "AGO", "values": {"2022": 35.6}},
        ]
    }
}
TEXTO = "Access to electricity in Angola was {v1}% in 2022."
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


def test_every_generator_leaves_its_inputs_untouched() -> None:
    antes = [dict(c) for c in CITADOS]
    for gerar in h2.GERADORES.values():
        gerar(TEXTO, CITADOS, RESULTADOS)
    assert antes == CITADOS


def test_the_wrong_year_is_a_year_the_data_really_has() -> None:
    [(texto, cited, _)] = h2.d4_ano_errado(TEXTO, CITADOS, RESULTADOS)
    assert texto == TEXTO
    # Consistent: the wrong year's address AND its value, as when the model reads
    # the wrong point (a disagreeing declared value is D3).
    assert (cited[0]["year"], cited[0]["value"]) == ("2021", 47.0)


def test_the_wrong_country_has_the_same_indicator_and_year() -> None:
    [(_, cited, _)] = h2.d5_pais_errado(TEXTO, CITADOS, RESULTADOS)
    assert (cited[0]["country_code"], cited[0]["value"]) == ("MOZ", 33.2)


def test_the_wrong_indicator_has_the_same_country_and_year() -> None:
    [(_, cited, _)] = h2.d9_indicador_errado(TEXTO, CITADOS, RESULTADOS)
    assert (cited[0]["indicator_code"], cited[0]["value"]) == ("SP.POP", 35.6)


def test_a_typed_number_replaces_the_placeholder_and_its_citation() -> None:
    [(texto, cited, _)] = h2.d6_numero_escrito_a_mao(TEXTO, CITADOS, RESULTADOS)
    assert "{v1}" not in texto and "53.35" in texto
    assert cited == []


def test_the_prose_year_changes_and_the_citation_does_not() -> None:
    [(texto, cited, _)] = h2.d7_ano_errado_na_frase(TEXTO, CITADOS, RESULTADOS)
    assert texto.endswith("in 2021.")
    assert cited == CITADOS


def test_no_wrong_year_without_another_year_in_the_data() -> None:
    so_um_ano = {"f1": {"bundles": [RESULTADOS["f1"]["bundles"][1]]}}
    citado = [{**CITADOS[0], "country_code": "MOZ", "value": 33.2}]
    assert h2.d4_ano_errado(TEXTO, citado, so_um_ano) == []


def test_placeholder_parts_are_not_injected() -> None:
    # Parts ({v1:start_value}) are rebuilt by the server from their parent.
    parte = [{**CITADOS[0], "placeholder": "v1:start_value"}]
    assert h2.d2_morada_inexistente(TEXTO, parte, RESULTADOS) == []


def test_summary_counts_detections_and_false_positives() -> None:
    casos = [
        {"defeito": "OK0_sem_defeito", "detetado": False, "corrigido_pelo_servidor": False},
        {"defeito": "OK0_sem_defeito", "detetado": True, "corrigido_pelo_servidor": False},
        {"defeito": "D1_citacao_em_falta", "detetado": True, "corrigido_pelo_servidor": False},
        {"defeito": "D7_ano_errado_na_frase", "detetado": False, "corrigido_pelo_servidor": False},
    ]
    r = h2.resumir(casos)
    assert (r["tp"], r["fn"], r["fp"], r["tn"]) == (1, 1, 1, 1)
    assert r["precisao"] == 0.5 and r["recall"] == 0.5
    assert r["por_familia"]["referential"] == {"n": 1, "detetados": 0}


def test_no_typed_number_where_the_placeholder_has_parts() -> None:
    texto = "Emissions fell {v1}% from {v1:start} to {v1:end}."
    assert h2.d6_numero_escrito_a_mao(texto, CITADOS, RESULTADOS) == []


def test_only_verified_captures_are_bases() -> None:
    assert h2.base_valida({"erro": None, "state": {"status": "verified"}})
    assert not h2.base_valida({"erro": None, "state": {"status": "delivered_incomplete"}})
    assert not h2.base_valida({"erro": "Timeout", "state": {"status": "verified"}})

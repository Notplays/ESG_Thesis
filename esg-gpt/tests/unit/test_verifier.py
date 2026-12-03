"""Unit tests for src/agents/verifier.py — the reformulated H1 mechanism
(VERIFY_NUMBERS_ENABLED) for the LLM-first tool-calling architecture.

`_verify_enabled` is a module-level cache (same pattern as
src/tools/llm.py's `_client`/`_model` for LLM_PROVIDER) — tests set it
directly instead of going through env vars + import order, same rationale
as any other lazy-singleton cache in this codebase.
"""

from unittest.mock import AsyncMock, patch

import pytest

from src.agents import verifier
from src.models.state import ESGQueryState

_RESULTADO_FRLS = {
    "call_1": {
        "indicator_code": "AG.LND.FRLS.HA",
        "indicator_name": "Tree Cover Loss (hectares)",
        "bundles": [
            {
                "indicator_code": "AG.LND.FRLS.HA",
                "country_code": "PRT",
                "values": {"2024": 43381, "2025": 57136},
            }
        ],
    }
}


@pytest.fixture
def _resultado_com_valor():
    return _RESULTADO_FRLS


def _estado_verificacao(cited_values: list[dict]) -> dict:
    return {
        "trace_id": "t",
        "final_answer": "…",
        "cited_values": cited_values,
        "tool_call_results": _RESULTADO_FRLS,
        "messages": [],
        "unsupported_parts": [],
        "out_of_scope": [],
        "rewritten": None,
        "history_call_results": [],
        "iteration_count": 1,
        "fallback_level": "none",
        "prompt_versions": {},
        "token_usage": {},
    }


@pytest.fixture(autouse=True)
def _reset_verify_cache():
    verifier._verify_enabled = None
    yield
    verifier._verify_enabled = None


def _base_state(**overrides) -> ESGQueryState:
    state = {
        "trace_id": "trace-1",
        "final_answer": "Portugal's CO2 emissions per capita were 4.2 in 2021.",
        "cited_values": [],
        "tool_call_results": {},
    }
    state.update(overrides)
    return state


@pytest.mark.asyncio
async def test_final_answer_none_returns_empty_report():
    verifier._verify_enabled = True
    cited_values = [{"value": 1.0, "source_tool_call_id": "x"}]
    state = _base_state(final_answer=None, cited_values=cited_values)

    result = await verifier.run(state)

    report = result["verification"]
    assert report.checked_count == 0
    assert report.enabled is True


@pytest.mark.asyncio
async def test_no_cited_values_returns_empty_report():
    verifier._verify_enabled = True
    result = await verifier.run(_base_state(cited_values=[]))

    assert result["verification"].checked_count == 0


@pytest.mark.asyncio
async def test_disabled_skips_checking_entirely(monkeypatch):
    monkeypatch.delenv("VERIFY_NUMBERS_ENABLED", raising=False)
    verifier._verify_enabled = False
    cited = [{"value": 999.0, "source_tool_call_id": "call_1"}]  # would fail a real check
    state = _base_state(cited_values=cited, tool_call_results={"call_1": {"output": 4.2}})

    result = await verifier.run(state)

    report = result["verification"]
    assert report.enabled is False
    assert report.checked_count == 1
    assert report.verified_count == 0
    assert result["cited_values"] == cited  # untouched


@pytest.mark.asyncio
async def test_disabled_still_reads_parts_from_their_address():
    """ADR 391: sem verificação, uma PARTE ({v1:year}) lê-se da morada. Antes saía
    o valor do pai no lugar do ano ("71.288 anos em 71.288"); a citação do
    modelo (v1) continua com o valor que ele declarou, por verificar."""
    verifier._verify_enabled = False
    pai = {
        "placeholder": "v1",
        "value": 999.0,  # declarado pelo modelo: fica como está
        "country_code": "PRT",
        "indicator_code": "AG.LND.FRLS.HA",
        "year": "2025",
        "field": "value",
        "source_tool_call_id": "call_1",
    }
    ano = {**pai, "placeholder": "v1_year", "field": "year", "e_parte": True, "parte_de": "v1"}
    nome = {**pai, "placeholder": "v1_indicator", "field": "indicator_name", "e_parte": True}
    valor = {**pai, "placeholder": "v1_end_value", "field": "value", "e_parte": True}
    state = _base_state(cited_values=[pai, ano, nome, valor], tool_call_results=_RESULTADO_FRLS)

    result = await verifier.run(state)

    por_marcador = {c["placeholder"]: c["value"] for c in result["cited_values"]}
    assert por_marcador == {
        "v1": 999.0,
        "v1_year": 2025.0,
        "v1_indicator": "Tree Cover Loss (hectares)",
        "v1_end_value": 57136,
    }
    assert result["verification"].enabled is False
    assert result["verification"].verified_count == 0


@pytest.mark.asyncio
async def test_disabled_leaves_an_unresolvable_part_as_it_was():
    verifier._verify_enabled = False
    parte = {
        "placeholder": "v1_year",
        "value": 1.0,
        "field": "year",
        "e_parte": True,
        "source_tool_call_id": "nao_existe",
    }
    result = await verifier.run(_base_state(cited_values=[parte]))

    assert result["cited_values"] == [parte]


@pytest.mark.asyncio
async def test_disabled_reads_the_year_of_a_computed_part_from_its_inputs():
    """ADR 391, the computed branch: a {v2:year} part of a run_analysis has no
    year of its own, and with verification off it still shows the inputs' year,
    never the parent's value ("(ano 0.000379)")."""
    verifier._verify_enabled = False
    parte = {
        "placeholder": "v2_year",
        "value": 0.000379,  # herdado do pai
        "field": "year",
        "e_parte": True,
        "parte_de": "v2",
        "source_tool_call_id": "call_calc",
    }
    resultados = {
        "call_calc": {
            "output": 0.000379,
            "code": "...",
            "inputs_used": [
                {"country_code": "POL", "indicator_code": "A", "year": "2024", "value": 1.0},
                {"country_code": "POL", "indicator_code": "B", "year": "2024", "value": 2.0},
            ],
        }
    }
    result = await verifier.run(_base_state(cited_values=[parte], tool_call_results=resultados))

    assert result["cited_values"][0]["value"] == 2024


@pytest.mark.asyncio
async def test_corrects_when_source_has_explicit_null_error_key():
    """Live-found bug: AnalysisResult.model_dump() (run_analysis) ALWAYS has
    an "error" key, even on success (value None) — unlike fetch_*/resolve_*,
    which omit it entirely when they succeed. `"error" in source` classified
    this as an unusable source even on success; the VALUE (`.get("error")`)
    must decide, never key presence.

    Since ADR 103 this citation takes the construction path — it names a
    run_analysis result, and a computed value is addressed by its own call.
    The bug guarded here is unchanged: `resolve()` also gives up only when
    `error` holds a value, so an `error: None` must still not block it. What
    changed is the mechanism, hence the counters."""
    verifier._verify_enabled = True
    state = _base_state(
        cited_values=[{"value": 999.0, "source_tool_call_id": "call_1"}],
        tool_call_results={
            "call_1": {
                "code": "result = 4.2",
                "output": 4.2,
                "stdout": "",
                "error": None,
                "method_description": "",
                "formula": "",
                "formula_with_values": "",
            }
        },
    )

    result = await verifier.run(state)

    report = result["verification"]
    assert report.reference_resolved_count == 1
    # The model typed 999.0; the reader sees the result's own number.
    assert report.reference_mismatch_count == 1
    assert result["cited_values"][0]["value"] == 4.2


# --- a fabricated source_tool_call_id is repaired, not just tolerated ---


@pytest.mark.asyncio
async def test_an_invented_source_id_is_rewritten_to_the_result_that_holds_the_value():
    """Observed live: the model cited "call_5" for a value whose real
    source was "call_AmBQ...". Tolerating it kept the number honest but
    left lineage unable to resolve tool_name or data_snapshot_id — an
    answer claiming provenance it did not have."""
    state = _base_state(
        cited_values=[
            {
                "placeholder": "v1",
                "value": 4.637,
                "source_tool_call_id": "call_5",
                "country_code": "NOR",
                "year": "2025",
            }
        ],
        tool_call_results={
            "call_real": {
                "bundles": [
                    {"country_code": "NOR", "values": {"2025": 4.637}, "data_snapshot_id": "snap-9"}
                ]
            }
        },
    )

    result = await verifier.run(state)

    assert result["cited_values"][0]["source_tool_call_id"] == "call_real"
    assert result["cited_values"][0]["verified"] is True
    assert result["verification"].repaired_source_count == 1
    assert result["verification"].verified_count == 1


@pytest.mark.asyncio
async def test_a_correct_source_id_is_left_untouched():
    state = _base_state(
        cited_values=[
            {
                "placeholder": "v1",
                "value": 4.637,
                "source_tool_call_id": "call_real",
                "country_code": "NOR",
                "year": "2025",
            }
        ],
        tool_call_results={
            "call_real": {
                "bundles": [
                    {"country_code": "NOR", "values": {"2025": 4.637}, "data_snapshot_id": "snap-9"}
                ]
            }
        },
    )

    result = await verifier.run(state)

    assert result["cited_values"][0]["source_tool_call_id"] == "call_real"
    assert result["verification"].repaired_source_count == 0


@pytest.mark.asyncio
async def test_a_citation_without_a_resolvable_address_is_a_gap():
    """ADR 107: uma regra só. Sem morada que resolva, o marcador fica
    visível — nunca se cai para o número que o modelo declarou, porque
    procurá-lo nos resultados abençoaria uma fabricação que coincidisse
    por acaso com qualquer número do turno."""
    verifier._verify_enabled = True
    state = _base_state(
        cited_values=[{"placeholder": "v1", "value": 4.2, "source_tool_call_id": "call_1"}],
        tool_call_results={"call_1": {"output": 4.2}},
    )

    result = await verifier.run(state)

    report = result["verification"]
    assert report.reference_unresolved_count == 1
    assert report.verified_count == 0
    assert result["cited_values"][0]["unresolved"] is True


@pytest.mark.asyncio
async def test_a_model_citing_the_year_label_gets_the_year(_resultado_com_valor):
    """Observado em uso real (ADR 144): "o ano mais recente sendo {v1}" com
    value=2025 e morada (PRT, AG.LND.FRLS.HA, 2025). O endereço resolvia
    para 57136 hectares e a frase saía a dizer que o ano é 57136 — número
    verdadeiro, frase falsa, e etiquetada como verificada."""
    state = _estado_verificacao(
        [
            {
                "placeholder": "v1",
                "value": 2025,
                "source_tool_call_id": "call_1",
                "country_code": "PRT",
                "indicator_code": "AG.LND.FRLS.HA",
                "year": "2025",
            }
        ]
    )

    out = await verifier.run(state)

    assert out["cited_values"][0]["value"] == 2025
    assert out["verification"].reference_mismatch_count == 0


@pytest.mark.asyncio
async def test_citing_the_value_is_untouched(_resultado_com_valor):
    """O caso normal não pode mudar: a inferência do ano só dispara quando o
    valor declarado É o ano da própria morada."""
    state = _estado_verificacao(
        [
            {
                "placeholder": "v1",
                "value": 57136,
                "source_tool_call_id": "call_1",
                "country_code": "PRT",
                "indicator_code": "AG.LND.FRLS.HA",
                "year": "2025",
            }
        ]
    )

    out = await verifier.run(state)

    assert out["cited_values"][0]["value"] == 57136
    assert out["verification"].reference_mismatch_count == 0


@pytest.mark.asyncio
async def test_an_arbitrary_number_is_still_corrected_from_source(_resultado_com_valor):
    """A correção não pode abrir um caminho para o valor declarado: quem
    aponta certo e escreve um número qualquer continua a ser corrigido."""
    state = _estado_verificacao(
        [
            {
                "placeholder": "v1",
                "value": 99999,
                "source_tool_call_id": "call_1",
                "country_code": "PRT",
                "indicator_code": "AG.LND.FRLS.HA",
                "year": "2025",
            }
        ]
    )

    out = await verifier.run(state)

    assert out["cited_values"][0]["value"] == 57136
    assert out["verification"].reference_mismatch_count == 1


@pytest.mark.asyncio
async def test_field_year_writes_the_year_of_the_addressed_point(_resultado_com_valor):
    """O modelo diz explicitamente que cita o rótulo (ADR 145). Não depende
    de o valor declarado coincidir com o ano — a heurística da ADR 144 só
    apanhava esse caso."""
    state = _estado_verificacao(
        [
            {
                "placeholder": "v1",
                "value": 0,  # o modelo nem se dá ao trabalho de declarar o ano
                "field": "year",
                "source_tool_call_id": "call_1",
                "country_code": "PRT",
                "indicator_code": "AG.LND.FRLS.HA",
                "year": "2025",
            }
        ]
    )

    out = await verifier.run(state)

    assert out["cited_values"][0]["value"] == 2025
    assert out["cited_values"][0]["verified"] is True


@pytest.mark.asyncio
async def test_field_value_is_the_default_and_unchanged(_resultado_com_valor):
    """Sem `field`, tudo se mantém: é o caminho de todas as citações que já
    existem."""
    state = _estado_verificacao(
        [
            {
                "placeholder": "v1",
                "value": 57136,
                "source_tool_call_id": "call_1",
                "country_code": "PRT",
                "indicator_code": "AG.LND.FRLS.HA",
                "year": "2025",
            }
        ]
    )

    out = await verifier.run(state)

    assert out["cited_values"][0]["value"] == 57136


@pytest.mark.asyncio
async def test_field_year_without_a_year_in_the_address_falls_back(_resultado_com_valor):
    """Pedir o ano de uma morada que não nomeia ano não pode inventar um:
    escreve-se o valor, como sempre."""
    state = _estado_verificacao(
        [
            {
                "placeholder": "v1",
                "value": 57136,
                "field": "year",
                "source_tool_call_id": "call_1",
                "country_code": "PRT",
                "indicator_code": "AG.LND.FRLS.HA",
            }
        ]
    )

    out = await verifier.run(state)

    assert out["cited_values"][0]["value"] == 57136


@pytest.mark.asyncio
async def test_the_indicator_code_can_be_cited_as_text(_resultado_com_valor):
    """Observado em uso real (ADR 149): o modelo escreveu "(código {v3})" e
    o código não é número — o marcador ficava por preencher e a resposta
    descia a delivered_low_confidence por um dado que a ferramenta tinha."""
    state = _estado_verificacao(
        [
            {
                "placeholder": "v1",
                "value": 0,
                "field": "indicator_code",
                "source_tool_call_id": "call_1",
                "country_code": "PRT",
                "indicator_code": "AG.LND.FRLS.HA",
                "year": "2025",
            }
        ]
    )

    out = await verifier.run(state)

    assert out["cited_values"][0]["value"] == "AG.LND.FRLS.HA"
    assert out["cited_values"][0]["verified"] is True


@pytest.mark.asyncio
async def test_the_indicator_name_comes_from_the_tool_result(_resultado_com_valor):
    """Vem do RESULTADO, não do que o modelo escreveu — é a mesma regra dos
    números."""
    state = _estado_verificacao(
        [
            {
                "placeholder": "v1",
                "value": 0,
                "field": "indicator_name",
                "source_tool_call_id": "call_1",
                "country_code": "PRT",
                "indicator_code": "AG.LND.FRLS.HA",
                "year": "2025",
            }
        ]
    )

    out = await verifier.run(state)

    assert out["cited_values"][0]["value"] == "Tree Cover Loss (hectares)"


@pytest.mark.asyncio
async def test_a_text_attribute_resolves_even_with_an_invented_tool_call_id(_resultado_com_valor):
    """O modelo inventa ids descritivos com frequência conhecida (ADR 116).
    Para um atributo de texto, a morada semântica — o indicador — chega."""
    state = _estado_verificacao(
        [
            {
                "placeholder": "v1",
                "value": 0,
                "field": "indicator_code",
                "source_tool_call_id": "call_fetch_indicator_data_1",
                "indicator_code": "AG.LND.FRLS.HA",
            }
        ]
    )

    out = await verifier.run(state)

    assert out["cited_values"][0]["value"] == "AG.LND.FRLS.HA"
    assert out["cited_values"][0]["source_tool_call_id"] == "call_1"


@pytest.mark.asyncio
async def test_a_text_attribute_with_no_matching_result_is_a_gap(_resultado_com_valor):
    """Sem resultado que o suporte, é lacuna — nunca o que o modelo escreveu."""
    state = _estado_verificacao(
        [
            {
                "placeholder": "v1",
                "value": 0,
                "field": "indicator_name",
                "source_tool_call_id": "inventado",
                "indicator_code": "NAO.EXISTE",
            }
        ]
    )

    out = await verifier.run(state)

    assert out["cited_values"][0]["unresolved"] is True
    assert out["verification"].reference_unresolved_count == 1


@pytest.mark.asyncio
async def test_a_text_attribute_without_an_indicator_resolves_when_unambiguous(
    _resultado_com_valor,
):
    """O modelo nem sempre põe o indicador na morada. Com um só indicador no
    turno não há dúvida; com dois haveria, e aí é lacuna (ADR 149)."""
    state = _estado_verificacao(
        [{"placeholder": "v1", "value": 0, "field": "indicator_name", "source_tool_call_id": "x"}]
    )

    out = await verifier.run(state)

    assert out["cited_values"][0]["value"] == "Tree Cover Loss (hectares)"


@pytest.mark.asyncio
async def test_two_indicators_make_a_bare_text_citation_a_gap():
    """Ambíguo é lacuna, nunca um palpite — a mesma regra dos números."""
    state = _estado_verificacao(
        [{"placeholder": "v1", "value": 0, "field": "indicator_name", "source_tool_call_id": "x"}]
    )
    state["tool_call_results"] = {
        "call_1": {"indicator_code": "A", "indicator_name": "Indicador A", "bundles": []},
        "call_2": {"indicator_code": "B", "indicator_name": "Indicador B", "bundles": []},
    }

    out = await verifier.run(state)

    assert out["cited_values"][0]["unresolved"] is True


# --- fundamentação ligada ao nó de verificação (Fase 4.5) ----------------


@pytest.mark.asyncio
async def test_grounding_runs_even_when_no_value_was_cited():
    """A resposta interpretativa é exactamente a que não cita números — e é
    a que esta métrica existe para julgar. Antes da 4.5 o nó saía a meio e o
    grounding.py ficava sem um único chamador."""
    verifier._verify_enabled = True
    state = _base_state(
        final_answer="A queda seguiu-se à reforma do uso do solo.",
        cited_values=[],
        retrieved_chunks=[
            {
                "chunk_id": "c1",
                "text": "A reforma do uso do solo reduziu a desflorestação.",
                "score": 0.7,
            }
        ],
    )

    with patch("src.tools.embeddings.embed", AsyncMock(return_value=[[1.0, 0.0], [1.0, 0.0]])):
        result = await verifier.run(state)

    assert result["grounding"].enabled
    assert result["grounding"].skipped is False
    assert result["grounding"].score is not None


@pytest.mark.asyncio
async def test_no_retrieved_chunk_is_the_knowledge_mode_skip_not_a_failure():
    verifier._verify_enabled = True
    state = _base_state(final_answer="A queda deveu-se ao mix energético.", cited_values=[])

    result = await verifier.run(state)

    assert result["grounding"].skipped is True
    assert result["grounding"].reason == "no_corpus_coverage"


@pytest.mark.asyncio
async def test_a_degraded_turn_has_no_grounding_report():
    """Sem resposta não há prosa para pontuar, e um relatório vazio diria que
    a fundamentação foi medida e falhou."""
    verifier._verify_enabled = True

    result = await verifier.run(_base_state(final_answer=None))

    assert result["grounding"] is None


# --- desvio material vs arredondamento (ADR 169) -------------------------


@pytest.mark.parametrize(
    ("declarado", "morada", "arredondamento"),
    [
        (36.2, 36.155, True),  # a mesma quantidade, menos precisão
        (59.0, 58.9818, True),
        (100, 99.6, True),
        (57136, 2023, False),  # o caso observado ao vivo: hectares onde era um ano
        (384.9, 384935.7, False),  # erro de ESCALA: a unidade na prosa era a do modelo
        (1.0, 0.5, False),
        (2023, 2500.4, False),
    ],
)
def test_a_mismatch_is_material_unless_it_is_a_rounding(declarado, morada, arredondamento):
    """A distinção que decide o estado, e sem limiar calibrado: se a frase que o
    modelo escreveu aguenta o número que o servidor inseriu, o desvio é
    benigno."""
    assert verifier._is_rounding(declarado, morada) is arredondamento


def test_the_integer_precision_rule_is_permissive_and_that_is_recorded():
    """LIMITE conhecido: o valor chega como float e `12` e `12.0` são
    indistinguíveis, pelo que 11.6 conta como arredondamento de 12. A diferença
    relativa fica guardada para o limite poder ser revisto com dados."""
    assert verifier._is_rounding(12.0, 11.6) is True
    assert verifier._relative_difference(12.0, 11.6) == pytest.approx(0.034, abs=0.001)


@pytest.mark.asyncio
async def test_the_magnitude_of_every_mismatch_is_recorded():
    """A contagem sozinha não era acionável: 820 turnos deram sete desvios e
    nenhuma quantidade guardada, o que impediu calibrar qualquer limiar."""
    verifier._verify_enabled = True
    state = _base_state(
        final_answer="A área foi {v1}.",
        cited_values=[
            {"placeholder": "v1", "value": 57136, "source_tool_call_id": "call_1", "year": 2023}
        ],
        tool_call_results={
            "call_1": {
                "bundles": [{"indicator_code": "AG.LND.FRST.ZS", "values": {"2023": 36.155}}]
            }
        },
    )

    result = await verifier.run(state)

    desvios = result["verification"].reference_mismatches
    assert len(desvios) == 1
    assert desvios[0]["claimed"] == 57136
    assert desvios[0]["addressed"] == 36.155
    assert desvios[0]["rounding"] is False
    assert desvios[0]["relative_difference"] > 100
    assert result["verification"].material_mismatch_count == 1


@pytest.mark.asyncio
async def test_a_rounding_mismatch_is_counted_but_not_material():
    verifier._verify_enabled = True
    state = _base_state(
        final_answer="A área foi {v1}.",
        cited_values=[
            {"placeholder": "v1", "value": 36.2, "source_tool_call_id": "call_1", "year": 2023}
        ],
        tool_call_results={
            "call_1": {
                "bundles": [{"indicator_code": "AG.LND.FRST.ZS", "values": {"2023": 36.155}}]
            }
        },
    )

    result = await verifier.run(state)

    assert result["verification"].reference_mismatch_count == 1
    assert result["verification"].material_mismatch_count == 0


# --- o país que a FRASE nomeia (ADR 170) ---------------------------------


def _dois_paises(prt_year: str = "2023") -> dict:
    return {
        "call_1": {
            "bundles": [
                {
                    "indicator_code": "AG.LND.FRST.ZS",
                    "country_code": "BRA",
                    "values": {"2023": 58.98},
                },
                {
                    "indicator_code": "AG.LND.FRST.ZS",
                    "country_code": "PRT",
                    "values": {prt_year: 36.16},
                },
            ]
        }
    }


@pytest.mark.asyncio
async def test_the_country_named_in_the_sentence_wins_over_the_address():
    """Reparado, não avisado: a morada estava incompleta e o servidor sabe
    completá-la a partir do texto. Antes, o número certo do país errado saía
    como `verified` — a pior saída possível, porque nada na frase estranha."""
    verifier._verify_enabled = True
    state = _base_state(
        locale="pt",
        final_answer="Em Portugal a área florestal era {v1}% do território em 2023.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": 36.2,
                "source_tool_call_id": "call_1",
                "year": 2023,
                "country_code": "BRA",
            }
        ],
        tool_call_results=_dois_paises(),
    )

    result = await verifier.run(state)

    assert result["cited_values"][0]["value"] == 36.16
    assert result["cited_values"][0]["country_code"] == "PRT"
    assert result["verification"].country_repaired_count == 1
    # Reparado é reparado: não fica também a contar como desvio material.
    assert result["verification"].material_mismatch_count == 0


@pytest.mark.asyncio
async def test_a_sentence_country_without_a_value_becomes_a_gap():
    """A frase nomeia um país que o turno tem, mas não naquele ano. O servidor
    não sabe completar a morada, e um valor real no sítio errado é pior do que
    um espaço em branco visível."""
    verifier._verify_enabled = True
    state = _base_state(
        locale="pt",
        final_answer="Em Portugal a área florestal era {v1}% do território em 2023.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": 36.2,
                "source_tool_call_id": "call_1",
                "year": 2023,
                "country_code": "BRA",
            }
        ],
        tool_call_results=_dois_paises(prt_year="2015"),
    )

    result = await verifier.run(state)

    assert result["cited_values"][0].get("unresolved") is True
    assert result["verification"].reference_unresolved_count == 1


@pytest.mark.asyncio
async def test_a_sentence_that_agrees_with_the_address_changes_nothing():
    verifier._verify_enabled = True
    state = _base_state(
        locale="pt",
        final_answer="No Brasil a área florestal era {v1}% do território em 2023.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": 58.98,
                "source_tool_call_id": "call_1",
                "year": 2023,
                "country_code": "BRA",
            }
        ],
        tool_call_results=_dois_paises(),
    )

    result = await verifier.run(state)

    assert result["cited_values"][0]["value"] == 58.98
    assert result["verification"].country_repaired_count == 0


@pytest.mark.asyncio
async def test_a_sentence_naming_two_countries_is_not_repaired():
    """Uma frase comparativa não diz qual dos países pertence a este marcador, e
    adivinhar seria pior do que não verificar."""
    verifier._verify_enabled = True
    state = _base_state(
        locale="pt",
        final_answer="O Brasil tinha {v1}% de floresta, contra Portugal no mesmo ano.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": 58.98,
                "source_tool_call_id": "call_1",
                "year": 2023,
                "country_code": "BRA",
            }
        ],
        tool_call_results=_dois_paises(),
    )

    result = await verifier.run(state)

    assert result["verification"].country_repaired_count == 0
    assert result["cited_values"][0]["value"] == 58.98


@pytest.mark.asyncio
async def test_the_check_works_with_english_names_too():
    """Os nomes são procurados no locale da resposta E em inglês: o corpus e os
    catálogos são ingleses, e o modelo mistura."""
    verifier._verify_enabled = True
    state = _base_state(
        locale="en",
        final_answer="In Portugal, forest area was {v1}% of land in 2023.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": 36.2,
                "source_tool_call_id": "call_1",
                "year": 2023,
                "country_code": "BRA",
            }
        ],
        tool_call_results=_dois_paises(),
    )

    result = await verifier.run(state)

    assert result["cited_values"][0]["value"] == 36.16
    assert result["verification"].country_repaired_count == 1


def test_only_the_sentence_is_read_not_the_whole_answer():
    """Num parágrafo com dois países ambos apareceriam, e a verificação não
    decidiria nada — a frase é a unidade certa."""
    resposta = (
        "O Brasil tinha 58.98% de floresta em 2023. Em Portugal o valor era {v1}%. "
        "Ambos publicam dados anuais."
    )
    frase = verifier._sentence_with(resposta, "v1")

    assert "Portugal" in frase
    assert "Brasil" not in frase


# --------------------------------------------------------------------------
# Atributos do catálogo, vindos do explain_indicator (ADR 179)
# --------------------------------------------------------------------------

_RESULTADO_EXPLAIN = {
    "call_explain": {
        "indicator_code": "AG.LND.FRLS.HA",
        # O explain_indicator chama-lhe `name`; um fetch_* chama-lhe
        # `indicator_name`. A mesma coisa com duas chaves — era isto que
        # deixava o marcador por preencher.
        "name": "Tree Cover Loss (hectares)",
        "unit": "hectares",
        "periodicity": "Annual",
        "aggregation_method": "Sum",
        "source_organization": "Global Forest Watch",
        "long_definition": "Uma definição com muitos parágrafos. " * 30,
    }
}


def _estado_explain(cited_values: list[dict]) -> dict:
    return {**_estado_verificacao(cited_values), "tool_call_results": _RESULTADO_EXPLAIN}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("campo", "esperado"),
    [
        ("unit", "hectares"),
        ("periodicity", "Annual"),
        ("aggregation_method", "Sum"),
        ("source_organization", "Global Forest Watch"),
        ("indicator_name", "Tree Cover Loss (hectares)"),
    ],
)
async def test_a_catalog_attribute_resolves_against_an_explain_indicator_result(campo, esperado):
    """A metade que faltava à ADR 141: os marcadores que sobravam em respostas
    explicativas eram endereços para o `explain_indicator`, que o verificador não
    sabia ler — não citações a faltar."""
    state = _estado_explain(
        [
            {
                "placeholder": "v1",
                "value": 0,
                "field": campo,
                "source_tool_call_id": "call_explain",
                "indicator_code": "AG.LND.FRLS.HA",
            }
        ]
    )

    out = await verifier.run(state)

    assert out["cited_values"][0]["value"] == esperado
    assert out["cited_values"][0]["verified"] is True
    assert out["verification"].reference_unresolved_count == 0


@pytest.mark.asyncio
async def test_the_catalog_name_still_resolves_when_the_key_is_indicator_name():
    """A chave antiga não pode deixar de funcionar por a nova existir."""
    state = _estado_verificacao(
        [
            {
                "placeholder": "v1",
                "value": 0,
                "field": "indicator_name",
                "source_tool_call_id": "call_1",
                "indicator_code": "AG.LND.FRLS.HA",
            }
        ]
    )

    out = await verifier.run(state)

    assert out["cited_values"][0]["value"] == "Tree Cover Loss (hectares)"


@pytest.mark.asyncio
async def test_long_catalog_prose_is_citable_because_the_alternative_is_a_gap():
    """Medido: recusar a prosa longa deixava TRÊS marcadores por preencher no
    texto — o defeito que a ADR 141 reportou. O modelo cita `long_definition`
    mesmo quando o `enum` não a oferece."""
    state = _estado_explain(
        [
            {
                "placeholder": "v1",
                "value": 0,
                "field": "long_definition",
                "source_tool_call_id": "call_explain",
                "indicator_code": "AG.LND.FRLS.HA",
            }
        ]
    )

    out = await verifier.run(state)

    assert out["cited_values"][0]["verified"] is True
    assert out["cited_values"][0]["value"].startswith("Uma definição com muitos parágrafos.")


@pytest.mark.asyncio
async def test_an_errored_explain_result_is_never_read_for_an_attribute():
    """Um resultado com `error` não é uma fonte: ler dele abençoava a mensagem
    de erro como se fosse o atributo."""
    state = {
        **_estado_verificacao([]),
        "tool_call_results": {
            "call_explain": {
                "error": "indicator_not_in_catalog",
                "message": "no catalog entry",
                "unit": "hectares",
            }
        },
        "cited_values": [
            {
                "placeholder": "v1",
                "value": 0,
                "field": "unit",
                "source_tool_call_id": "call_explain",
                "indicator_code": "AG.LND.FRLS.HA",
            }
        ],
    }

    out = await verifier.run(state)

    assert out["cited_values"][0].get("verified") is not True
    assert out["verification"].reference_unresolved_count == 1


def test_every_citable_text_field_is_announced_in_the_tool_schema():
    """O esquema ensina (ADR 149, 176). Um campo que o verificador sabe ler mas
    que o `field` não anuncia é um campo que o modelo nunca declara."""
    from src.agents import tools_registry

    schema = next(
        s for s in tools_registry.TOOL_SCHEMAS if s["function"]["name"] == "submit_final_answer"
    )
    campos = schema["function"]["parameters"]["properties"]["cited_values"]["items"]["properties"]
    anunciados = set(campos["field"]["enum"])
    # "name" é um alias interno da mesma coisa que "indicator_name": só existe
    # para ler a chave do explain_indicator, não para ser declarado.
    assert set(verifier._TEXT_FIELDS) - {"name"} <= anunciados | {"value"}


# --------------------------------------------------------------------------
# Coleções: um marcador que vale por uma lista (ADR 180)
# --------------------------------------------------------------------------

_RESULTADO_REGIOES = {
    "call_regions": {
        "regions": [
            {"code": "EU", "name": "European Union", "name_pt": "União Europeia"},
            {"code": "ASEAN", "name": "ASEAN", "name_pt": "ASEAN"},
        ],
        "count": 2,
    }
}


@pytest.mark.asyncio
async def test_a_collection_placeholder_is_rendered_by_the_server():
    """Medido (ADR 179): o modelo escrevia {v1} onde devia estar a lista e citava
    a contagem — "os grupos disponíveis: 14". Um marcador transporta um número, e
    uma lista não é um número. Agora transporta a enumeração, escrita pelo
    servidor a partir do resultado."""
    state = {
        **_estado_verificacao(
            [
                {
                    "placeholder": "v1",
                    "value": 0,
                    "field": "regions",
                    "source_tool_call_id": "call_regions",
                }
            ]
        ),
        "tool_call_results": _RESULTADO_REGIOES,
        "locale": "pt",
    }

    out = await verifier.run(state)

    assert out["cited_values"][0]["verified"] is True
    assert out["cited_values"][0]["value"] == "União Europeia (EU), ASEAN (ASEAN)"


@pytest.mark.asyncio
async def test_a_collection_is_rendered_in_the_answer_language():
    state = {
        **_estado_verificacao(
            [{"placeholder": "v1", "value": 0, "field": "regions", "source_tool_call_id": "x"}]
        ),
        "tool_call_results": _RESULTADO_REGIOES,
        "locale": "en",
    }

    out = await verifier.run(state)

    assert out["cited_values"][0]["value"] == "European Union (EU), ASEAN (ASEAN)"


@pytest.mark.asyncio
async def test_members_are_rendered_sorted_because_key_order_is_not_information():
    state = {
        **_estado_verificacao(
            [
                {
                    "placeholder": "v1",
                    "value": 0,
                    "field": "members",
                    "source_tool_call_id": "call_m",
                }
            ]
        ),
        "tool_call_results": {
            "call_m": {"region_code": "EU", "members": {"PRT": "Portugal", "ESP": "Espanha"}}
        },
    }

    out = await verifier.run(state)

    assert out["cited_values"][0]["value"] == "Espanha, Portugal"


@pytest.mark.asyncio
async def test_two_different_collections_with_no_usable_address_are_a_gap():
    """Ambíguo é lacuna, nunca um palpite — a mesma regra dos números."""
    state = {
        **_estado_verificacao(
            [{"placeholder": "v1", "value": 0, "field": "members", "source_tool_call_id": "nada"}]
        ),
        "tool_call_results": {
            "call_a": {"members": {"PRT": "Portugal"}},
            "call_b": {"members": {"BRA": "Brasil"}},
        },
    }

    out = await verifier.run(state)

    assert out["cited_values"][0].get("verified") is not True
    assert out["verification"].reference_unresolved_count == 1


@pytest.mark.asyncio
async def test_an_empty_collection_is_a_gap_not_an_empty_sentence():
    state = {
        **_estado_verificacao(
            [{"placeholder": "v1", "value": 0, "field": "regions", "source_tool_call_id": "call_x"}]
        ),
        "tool_call_results": {"call_x": {"regions": []}},
    }

    out = await verifier.run(state)

    assert out["cited_values"][0].get("verified") is not True


def test_every_collection_is_announced_in_its_own_surface_not_as_a_number_field():
    """Medido (ADR 180): oferecido como `field` de cited_values — cujo `value` é
    `type: "number"` — o modelo escolheu `count` em 4 de 4 corridas. Uma coleção
    tem de ter superfície própria, e NÃO pode estar entre os campos numéricos."""
    from src.agents import tools_registry

    schema = next(
        s for s in tools_registry.TOOL_SCHEMAS if s["function"]["name"] == "submit_final_answer"
    )
    propriedades = schema["function"]["parameters"]["properties"]
    colecoes = propriedades["cited_collections"]["items"]["properties"]["collection"]["enum"]
    assert set(verifier._COLLECTION_FIELDS) == set(colecoes)

    campos_numericos = propriedades["cited_values"]["items"]["properties"]["field"]["enum"]
    assert not set(verifier._COLLECTION_FIELDS) & set(campos_numericos)


@pytest.mark.asyncio
async def test_the_indicator_survey_list_is_written_by_the_server_too():
    """A terceira enumeração. Sem ela, perguntado que indicadores tem para um
    país, o modelo escrevia a lista de cabeça: zero citações, nomes do modelo."""
    state = {
        **_estado_verificacao(
            [
                {
                    "placeholder": "l1",
                    "value": 0,
                    "field": "indicator_names",
                    "source_tool_call_id": "call_s",
                }
            ]
        ),
        "tool_call_results": {
            "call_s": {
                "country_code": "CPV",
                "indicator_names": {
                    "AG.LND.FRST.ZS": "Forest area",
                    "EN.GHG.ALL.MT.CE.AR5": "GHG emissions",
                },
                "values": {},
            }
        },
    }

    out = await verifier.run(state)

    assert out["cited_values"][0]["verified"] is True
    assert out["cited_values"][0]["value"] == (
        "Forest area (AG.LND.FRST.ZS), GHG emissions (EN.GHG.ALL.MT.CE.AR5)"
    )


@pytest.mark.asyncio
async def test_catalog_topics_are_written_by_the_server():
    """A quarta enumeração. Sem ela o modelo escrevia os temas de cabeça."""
    state = {
        **_estado_verificacao(
            [{"placeholder": "l1", "value": 0, "field": "topics", "source_tool_call_id": "call_e"}]
        ),
        "tool_call_results": {
            "call_e": {
                "indicator_code": "AG.LND.FRST.ZS",
                "topics": ["Environment: Land use", "Climate Change"],
            }
        },
    }

    out = await verifier.run(state)

    assert out["cited_values"][0]["verified"] is True
    # Ordem da FONTE, não ordenada: aqui a ordem é do catálogo.
    assert out["cited_values"][0]["value"] == "Environment: Land use, Climate Change"


_RESULTADO_COBERTURA = {
    "call_c": {
        "country_code": "ETH",
        "coverage": {
            "SI.POV.NAHC": {
                "has_data": True,
                "earliest_year_with_data": 2011,
                "latest_year_with_data": 2016,
                "years_with_data": 2,
            },
            "SI.POV.DDAY": {"has_data": False, "years_with_data": 0},
        },
        "indicators_without_data": ["SI.POV.DDAY"],
    }
}


@pytest.mark.asyncio
async def test_coverage_is_rendered_without_a_single_word():
    """Este módulo lê valores, não escreve prosa: inventar "anos"/"years" aqui
    seria pôr texto localizável onde não há catálogo de traduções."""
    state = {
        **_estado_verificacao(
            [
                {
                    "placeholder": "l1",
                    "value": 0,
                    "field": "coverage",
                    "source_tool_call_id": "call_c",
                }
            ]
        ),
        "tool_call_results": _RESULTADO_COBERTURA,
    }

    out = await verifier.run(state)

    assert out["cited_values"][0]["value"] == "SI.POV.DDAY (—), SI.POV.NAHC (2011–2016)"


@pytest.mark.asyncio
async def test_the_empty_series_list_is_rendered_and_an_empty_one_is_a_gap():
    state = {
        **_estado_verificacao(
            [
                {
                    "placeholder": "l1",
                    "value": 0,
                    "field": "indicators_without_data",
                    "source_tool_call_id": "call_c",
                }
            ]
        ),
        "tool_call_results": _RESULTADO_COBERTURA,
    }
    out = await verifier.run(state)
    assert out["cited_values"][0]["value"] == "SI.POV.DDAY"

    # Nenhum indicador sem dados: "os indicadores sem dados são ___" com nada
    # lá dentro não é uma resposta.
    vazio = {
        **state,
        "tool_call_results": {"call_c": {"coverage": {}, "indicators_without_data": []}},
    }
    out = await verifier.run(vazio)
    assert out["cited_values"][0].get("verified") is not True


@pytest.mark.asyncio
async def test_grounding_ignores_the_chunks_the_low_context_gate_withheld():
    """Medido pelo arnês (ADR 182): o K-01 saía com regime `knowledge_mode` E
    estado `delivered_low_confidence` ao mesmo tempo, o que a §5.2 exclui — em
    Knowledge Mode o grounding é SALTADO. A causa: os candidatos retidos pelo
    limiar de contexto baixo ficam no estado para a §7.1 medir o Recall, e o
    grounding pontuava a resposta contra texto que o modelo nunca viu."""
    state = {
        **_estado_verificacao([]),
        "final_answer": "Uma explicação qualitativa sem fontes.",
        "retrieved_chunks": [
            {
                "chunk_id": "a",
                "text": "Um candidato irrelevante que não foi entregue.",
                "metadata": {},
                "score": 0.1,
                "rerank_score": 0.02,
                "withheld": True,
            }
        ],
    }

    relatorio = await verifier._score_grounding(state)

    assert relatorio.skipped is True
    assert relatorio.reason == "no_corpus_coverage"


@pytest.mark.asyncio
async def test_grounding_scores_the_chunks_that_were_delivered():
    """O outro lado: um excerto entregue É pontuado, e o `withheld` não existe
    para desligar o grounding por conveniência."""
    state = {
        **_estado_verificacao([]),
        "final_answer": "Uma explicação qualitativa.",
        "retrieved_chunks": [
            {
                "chunk_id": "a",
                "text": "Texto entregue ao modelo.",
                "metadata": {},
                "score": 0.9,
                "rerank_score": 0.8,
            }
        ],
    }

    with patch.object(verifier.grounding, "score_answer", new=AsyncMock()) as pontuar:
        await verifier._score_grounding(state)

    chunks_pontuados = pontuar.await_args.args[1]
    assert [c.chunk_id for c in chunks_pontuados] == ["a"]


# --- o `value` que chega como texto (ADR 183) ---


@pytest.mark.asyncio
async def test_a_numeric_string_is_the_same_quantity_and_still_verifies():
    """Observado ao vivo: o modelo escreveu `value: "2025"` em vez de 2025 e o
    turno inteiro caiu com `TypeError: unsupported operand type(s) for -: 'str'
    and 'float'`. O esquema da ferramenta declara `type: "number"`, mas um
    esquema não valida nada — o valor chega no JSON dos argumentos do modelo.
    Um número escrito em texto é a mesma quantidade: converte-se e verifica."""
    verifier._verify_enabled = True
    state = _base_state(
        cited_values=[
            {
                "value": "57136",
                "source_tool_call_id": "call_1",
                "country_code": "PRT",
                "year": "2025",
            }
        ],
        tool_call_results=_RESULTADO_FRLS,
    )

    result = await verifier.run(state)

    report = result["verification"]
    assert report.reference_unresolved_count == 0
    assert report.verified_count == 1
    assert result["cited_values"][0]["value"] == 57136


@pytest.mark.asyncio
async def test_a_value_that_is_not_a_number_is_a_gap_never_an_exception():
    """A citação não verificável é lacuna — o turno não se perde por causa
    dela. É o inverso do caso acima: nada aqui é uma quantidade."""
    verifier._verify_enabled = True
    state = _base_state(
        cited_values=[
            {"value": "muito elevado", "source_tool_call_id": "call_1", "country_code": "PRT"}
        ],
        tool_call_results=_RESULTADO_FRLS,
    )

    result = await verifier.run(state)

    assert result["verification"].reference_unresolved_count == 1
    assert result["cited_values"][0]["unresolved"] is True


# --- a frase que abrange dois países e assenta num só valor bruto (ADR 190) ---


_DOIS_PAISES = {
    "call_1": {
        "indicator_code": "EG.ELC.COAL.ZS",
        "bundles": [
            {"indicator_code": "EG.ELC.COAL.ZS", "country_code": "ZAF", "values": {"2023": 81.6}},
            {"indicator_code": "EG.ELC.COAL.ZS", "country_code": "POL", "values": {"2023": 60.1}},
        ],
    }
}


@pytest.mark.asyncio
async def test_a_gap_claim_resting_on_one_country_s_own_value_is_flagged():
    """Observado ao vivo e entregue como `verified`: "Polonia produce {v1}
    puntos porcentuales más ... que Sudáfrica", onde o valor endereçado é o da
    própria Polónia. O desvio material não o apanha porque o declarado e o
    endereçado coincidem — a citação está certa e a frase é que é falsa."""
    verifier._verify_enabled = True
    state = _base_state(
        final_answer="Poland produces {v1} percentage points more of its electricity "
        "from coal than South Africa.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": 60.1,
                "source_tool_call_id": "call_1",
                "country_code": "POL",
                "year": "2023",
            }
        ],
        tool_call_results=_DOIS_PAISES,
        locale="en",
    )

    report = (await verifier.run(state))["verification"]

    assert len(report.cross_country_claims) == 1
    assert report.cross_country_claims[0]["countries_named"] == ["POL", "ZAF"]


@pytest.mark.asyncio
async def test_side_by_side_reporting_of_two_countries_is_not_flagged():
    """Dois países e DOIS números é um relato lado a lado — o caso comum, e o
    que uma verificação ruidosa estragaria."""
    verifier._verify_enabled = True
    state = _base_state(
        final_answer="South Africa was at {v1}% and Poland at {v2}% in 2023.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": 81.6,
                "source_tool_call_id": "call_1",
                "country_code": "ZAF",
                "year": "2023",
            },
            {
                "placeholder": "v2",
                "value": 60.1,
                "source_tool_call_id": "call_1",
                "country_code": "POL",
                "year": "2023",
            },
        ],
        tool_call_results=_DOIS_PAISES,
        locale="en",
    )

    assert (await verifier.run(state))["verification"].cross_country_claims == []


@pytest.mark.asyncio
async def test_a_gap_that_came_from_a_calculation_is_not_flagged():
    """Uma relação entre dois países PODE assentar num só número — desde que o
    número seja a relação, calculada. É a diferença entre a frase sustentada e a
    frase que inventa o seu próprio sentido."""
    verifier._verify_enabled = True
    state = _base_state(
        final_answer="South Africa produces {v1} percentage points more than Poland.",
        cited_values=[
            {"placeholder": "v1", "value": 21.5, "source_tool_call_id": "call_calc"},
        ],
        tool_call_results={
            "call_calc": {
                "code": "result = 81.6 - 60.1",
                "output": 21.5,
                "stdout": "",
                "error": None,
                "method_description": "",
                "formula": "",
                "formula_with_values": "",
            },
            **_DOIS_PAISES,
        },
        locale="en",
    )

    assert (await verifier.run(state))["verification"].cross_country_claims == []


@pytest.mark.asyncio
async def test_a_single_country_sentence_is_never_flagged():
    verifier._verify_enabled = True
    state = _base_state(
        final_answer="South Africa was at {v1}% in 2023.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": 81.6,
                "source_tool_call_id": "call_1",
                "country_code": "ZAF",
                "year": "2023",
            }
        ],
        tool_call_results=_DOIS_PAISES,
        locale="en",
    )

    assert (await verifier.run(state))["verification"].cross_country_claims == []


@pytest.mark.asyncio
async def test_a_nested_country_name_does_not_invent_a_second_country():
    """'Niger' é substring de 'Nigeria' — e também 'Sudan' em 'South Sudan',
    'Guinea' em 'Equatorial Guinea'. Uma frase que nomeia só a Nigéria, num
    turno que também buscou o Níger, contava dois países e gerava um aviso
    falso. Os nomes mais longos primeiro, consumindo o que casa."""
    verifier._verify_enabled = True
    resultados = {
        "call_1": {
            "bundles": [
                {"country_code": "NGA", "values": {"2023": 70.0}},
                {"country_code": "NER", "values": {"2023": 20.0}},
            ]
        }
    }
    state = _base_state(
        final_answer="Nigeria produced {v1}% of its electricity from coal in 2023.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": 70.0,
                "source_tool_call_id": "call_1",
                "country_code": "NGA",
                "year": "2023",
            }
        ],
        tool_call_results=resultados,
        locale="en",
    )

    assert (await verifier.run(state))["verification"].cross_country_claims == []


def test_both_countries_are_still_found_when_one_name_nests_in_the_other():
    """A correção não pode passar a PERDER países: "Nigeria and Niger" nomeia
    os dois, e consumir o mais longo primeiro deixa o outro visível."""
    nomeados = verifier._countries_named_in(
        "Nigeria and Niger both report coal use.", {"NGA", "NER"}, "en"
    )

    assert nomeados == {"NGA", "NER"}


# --- um rácio calculado e não citado (ADR 193) ---


_COM_NORMALIZACAO = {
    "call_fetch": {
        "indicator_code": "EN.GHG.ALL.MT.CE.AR5",
        "bundles": [
            {
                "indicator_code": "EN.GHG.ALL.MT.CE.AR5",
                "country_code": "POL",
                "values": {"2024": 348.195},
            }
        ],
    },
    "call_calc": {
        "code": "result = 348.195 / 917767.106",
        "output": 0.00037939363665134433,
        "stdout": "",
        "error": None,
        "method_description": "",
        "formula": "GHG / GDP",
        "formula_with_values": "348.195 / 917767.106",
        "normalised": True,
    },
}


@pytest.mark.asyncio
async def test_citing_the_raw_numerator_of_a_computed_ratio_is_flagged():
    """Medido no D-09: "348.195 Mt CO2e por milhão de US$", onde 348.195 são as
    emissões TOTAIS e o rácio calculado era 0.000379. O desvio material é cego
    aqui porque o valor declarado coincide com o endereçado — a citação está
    correcta e é a unidade na frase que é falsa."""
    verifier._verify_enabled = True
    state = _base_state(
        final_answer="As emissões por milhão de dólares de PIB foram {v1} Mt CO2e.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": 348.195,
                "source_tool_call_id": "call_fetch",
                "country_code": "POL",
                "year": "2024",
            }
        ],
        tool_call_results=_COM_NORMALIZACAO,
        locale="pt",
    )

    report = (await verifier.run(state))["verification"]

    assert len(report.uncited_normalisations) == 1
    # O servidor SABE o número certo — está no resultado que ficou por citar.
    assert report.uncited_normalisations[0]["output"] == 0.00037939363665134433


@pytest.mark.asyncio
async def test_citing_the_computed_ratio_is_not_flagged():
    verifier._verify_enabled = True
    state = _base_state(
        final_answer="As emissões por milhão de dólares de PIB foram {v1} Mt CO2e.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": 0.00037939363665134433,
                "source_tool_call_id": "call_calc",
            }
        ],
        tool_call_results=_COM_NORMALIZACAO,
        locale="pt",
    )

    assert (await verifier.run(state))["verification"].uncited_normalisations == []


@pytest.mark.asyncio
async def test_a_normalisation_that_failed_is_not_something_to_cite():
    """Um cálculo sem valor é um pedido por servir (ADR 112), não uma citação
    esquecida — avisar aqui mandaria citar um `output` que não existe."""
    verifier._verify_enabled = True
    resultados = {
        **_COM_NORMALIZACAO,
        "call_calc": {**_COM_NORMALIZACAO["call_calc"], "output": None, "error": "sandbox_error"},
    }
    state = _base_state(
        final_answer="Não foi possível calcular; as emissões totais foram {v1} Mt.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": 348.195,
                "source_tool_call_id": "call_fetch",
                "country_code": "POL",
                "year": "2024",
            }
        ],
        tool_call_results=resultados,
        locale="pt",
    )

    assert (await verifier.run(state))["verification"].uncited_normalisations == []


# --- a citação diz O QUE o número é, não só onde vive (ADR 194) ---


_BRUTO_E_CALCULO = {
    "call_fetch": {
        "indicator_code": "EG.ELC.COAL.ZS",
        "bundles": [
            {"indicator_code": "EG.ELC.COAL.ZS", "country_code": "ZAF", "values": {"2023": 81.6}},
            {"indicator_code": "EG.ELC.COAL.ZS", "country_code": "POL", "values": {"2023": 60.1}},
        ],
    },
    "call_calc": {
        "code": "result = 81.6 - 60.1",
        "output": 21.5,
        "stdout": "",
        "error": None,
        "method_description": "",
        "formula": "ZAF - POL",
        "formula_with_values": "81.6 - 60.1",
    },
}


@pytest.mark.asyncio
async def test_a_computed_citation_pointing_at_a_raw_value_is_repaired_to_the_calculation():
    """A lacuna de arquitetura (ADR 194): a citação dizia só ONDE o número vive,
    nunca O QUE ele é, e por isso uma diferença podia endereçar qualquer valor
    bruto. Com `kind` declarado a incoerência é verificável, e com UM só cálculo
    no turno a morada repara-se — a mesma natureza da reparação de país."""
    verifier._verify_enabled = True
    state = _base_state(
        final_answer="A diferença é de {v1} pontos percentuais.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": 60.1,
                "kind": "computed",
                "source_tool_call_id": "call_fetch",
                "country_code": "POL",
                "year": "2023",
            }
        ],
        tool_call_results=_BRUTO_E_CALCULO,
        locale="pt",
    )

    resultado = await verifier.run(state)

    assert resultado["verification"].computed_address_repaired_count == 1
    # O leitor passa a ver o rácio calculado, não o valor de um dos países.
    assert resultado["cited_values"][0]["value"] == 21.5
    assert resultado["cited_values"][0]["source_tool_call_id"] == "call_calc"


@pytest.mark.asyncio
async def test_a_measured_citation_is_left_exactly_where_it_points():
    """O caso normal não pode ser mexido: um valor medido endereça o fetch."""
    verifier._verify_enabled = True
    state = _base_state(
        final_answer="A África do Sul estava em {v1}%.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": 81.6,
                "kind": "measured",
                "source_tool_call_id": "call_fetch",
                "country_code": "ZAF",
                "year": "2023",
            }
        ],
        tool_call_results=_BRUTO_E_CALCULO,
        locale="pt",
    )

    resultado = await verifier.run(state)

    assert resultado["verification"].computed_address_repaired_count == 0
    assert resultado["cited_values"][0]["value"] == 81.6


@pytest.mark.asyncio
async def test_with_two_calculations_the_address_is_not_guessed():
    """Com vários cálculos não se adivinha qual: marca-se e a reescrita recebe o
    caso. Uma reparação errada é um erro silencioso."""
    verifier._verify_enabled = True
    resultados = {
        **_BRUTO_E_CALCULO,
        "call_calc_2": {**_BRUTO_E_CALCULO["call_calc"], "output": 1.36},
    }
    state = _base_state(
        final_answer="A diferença é de {v1} pontos percentuais.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": 60.1,
                "kind": "computed",
                "source_tool_call_id": "call_fetch",
                "country_code": "POL",
                "year": "2023",
            }
        ],
        tool_call_results=resultados,
        locale="pt",
    )

    resultado = await verifier.run(state)

    assert resultado["verification"].computed_address_repaired_count == 0
    assert resultado["cited_values"][0].get("computed_but_raw") is True


# --- dois países, o MESMO número: uma morada repetida (ADR 201) ---


_DOIS_PER_CAPITA = {
    "call_1": {
        "indicator_code": "EN.GHG.ALL.PC.CE.AR5",
        "bundles": [
            {
                "indicator_code": "EN.GHG.ALL.PC.CE.AR5",
                "country_code": "POL",
                "values": {"2024": 9.52413306920307},
            },
            {
                "indicator_code": "EN.GHG.ALL.PC.CE.AR5",
                "country_code": "VNM",
                "values": {"2024": 5.78543407757655},
            },
        ],
    }
}


@pytest.mark.asyncio
async def test_the_same_value_for_two_countries_is_a_repeated_address():
    """Medido no M-07: "5.785 na Polónia e 5.785 no Vietname", com a Polónia a
    ter 9.524. Um número real debaixo do país errado. Dois países distintos com
    exactamente o mesmo valor em precisão completa não é um empate."""
    verifier._verify_enabled = True
    state = _base_state(
        final_answer="Emissões per capita: {v1} na Polónia e {v2} no Vietname.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": 5.78543407757655,
                "source_tool_call_id": "call_1",
                "country_code": "VNM",
                "year": "2024",
            },
            {
                "placeholder": "v2",
                "value": 5.78543407757655,
                "source_tool_call_id": "call_1",
                "country_code": "VNM",
                "year": "2024",
            },
        ],
        tool_call_results=_DOIS_PER_CAPITA,
        locale="pt",
    )

    report = (await verifier.run(state))["verification"]

    assert len(report.cross_country_claims) >= 1
    assert report.cross_country_claims[0]["identical_value"] == 5.78543407757655


@pytest.mark.asyncio
async def test_two_countries_with_their_own_values_stay_silent():
    """O relato lado a lado legítimo não pode ganhar aviso: é o caso comum."""
    verifier._verify_enabled = True
    state = _base_state(
        final_answer="Emissões per capita: {v1} na Polónia e {v2} no Vietname.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": 9.52413306920307,
                "source_tool_call_id": "call_1",
                "country_code": "POL",
                "year": "2024",
            },
            {
                "placeholder": "v2",
                "value": 5.78543407757655,
                "source_tool_call_id": "call_1",
                "country_code": "VNM",
                "year": "2024",
            },
        ],
        tool_call_results=_DOIS_PER_CAPITA,
        locale="pt",
    )

    assert (await verifier.run(state))["verification"].cross_country_claims == []


def test_european_portuguese_country_names_are_matched():
    """Os nomes localizados vêm em português do BRASIL ("Polônia", "Vietnã") e o
    sistema responde em português europeu ("Polónia", "Vietname"). A comparação
    falhava em silêncio, e com ela a reparação de país da ADR 170 e a verificação
    da ADR 190 — nenhuma via Portugal numa resposta em pt (ADR 201)."""
    frase = "Emissões per capita: 9.5 na Polónia e 5.8 no Vietname."

    assert verifier._countries_named_in(frase, {"POL", "VNM"}, "pt") == {"POL", "VNM"}


def test_the_single_country_repair_also_sees_the_european_spelling():
    """A ADR 170 lê o país da FRASE para completar a morada. Sem acentos
    normalizados, uma resposta em pt sobre Portugal nunca era reparável."""
    assert (
        verifier._country_named_in_sentence(
            "Em Portugal o valor foi {v1}%.", "v1", {"PRT", "BRA"}, "pt"
        )
        == "PRT"
    )


@pytest.mark.asyncio
async def test_one_datum_doing_two_jobs_is_caught_even_without_countries():
    """Observado ao vivo (ADR 229): sem dados utilizáveis, o modelo citou a
    CONTAGEM DE REGIÕES de `list_regions` como se fosse a percentagem de acesso
    a electricidade — da UE e da Ásia, o mesmo 14. A regra da ADR 201 não
    disparou por duas razões: "UE" e "Ásia" não são países, e a frase tinha
    também marcadores por resolver.

    Duas citações com o mesmo valor E a mesma chamada não são um empate entre
    dois dados: são um dado só, citado duas vezes."""
    verifier._verify_enabled = True
    state = _base_state(
        final_answer="La cobertura para la UE es {v1}% y para Asia es {v2}%.",
        cited_values=[
            {"placeholder": "v1", "value": 14.0, "source_tool_call_id": "call_r", "field": "count"},
            {"placeholder": "v2", "value": 14.0, "source_tool_call_id": "call_r", "field": "count"},
        ],
        tool_call_results={"call_r": {"regions": ["EUU", "ECS"], "count": 14}},
        locale="es",
    )

    resultado = await verifier.run(state)

    assert resultado["verification"].cross_country_claims


@pytest.mark.asyncio
async def test_two_different_values_from_one_call_are_a_normal_side_by_side():
    """O caso comum tem de passar sem aviso: dois sujeitos, dois números
    distintos, uma só chamada que os trouxe aos dois."""
    verifier._verify_enabled = True
    state = _base_state(
        final_answer="La cobertura para la UE es {v1}% y para Asia es {v2}%.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": 99.8,
                "source_tool_call_id": "call_f",
                "country_code": "EUU",
            },
            {
                "placeholder": "v2",
                "value": 91.2,
                "source_tool_call_id": "call_f",
                "country_code": "ECS",
            },
        ],
        tool_call_results={
            "call_f": {
                "indicator_code": "EG.ELC.ACCS.ZS",
                "year": 2023,
                "values": {"EUU": 99.8, "ECS": 91.2},
            }
        },
        locale="es",
    )

    resultado = await verifier.run(state)

    assert not resultado["verification"].cross_country_claims


# --------------------------------------------------------------------------
# `governing_count` — das verificadas, quantas escrevem no texto
# --------------------------------------------------------------------------


def test_a_citation_that_governs_no_text_is_counted_apart():
    """O defeito medido no M-09: `checked_count=2, verified_count=1` numa
    resposta onde nenhuma citação escreve uma palavra. O modelo cita "Annual" do
    catálogo e depois escreve "anual" em prosa — a citação resolve, o contador
    sobe, e o texto não tem marcador nenhum dela."""
    citadas = [
        {"placeholder": "v1", "verified": True},
        {"placeholder": "l1", "verified": True},
    ]
    # Nenhum dos dois marcadores aparece: a resposta foi escrita em prosa.
    assert verifier._citacoes_que_governam_o_texto(citadas, "A periodicidade é anual.") == 0
    # Um aparece.
    assert verifier._citacoes_que_governam_o_texto(citadas, "A periodicidade é {v1}.") == 1


def test_only_verified_citations_count_as_governing():
    """Um marcador no texto cuja citação NÃO verificou não governa nada — chega
    ao leitor como travessão (ADR 205). Contá-lo aqui media o oposto."""
    citadas = [{"placeholder": "v1", "verified": False}]
    assert verifier._citacoes_que_governam_o_texto(citadas, "Foi {v1}.") == 0


def test_the_two_counters_are_reported_side_by_side():
    """SEGUNDO contador e não uma redefinição: mudar o significado do
    `verified_count` rompia a continuidade com o que já foi medido."""
    from src.models.contracts import VerificationReport

    r = VerificationReport(enabled=True, checked_count=2, verified_count=1)
    # O default não inventa governo onde não foi medido.
    assert r.governing_count == 0


@pytest.mark.asyncio
async def test_country_name_reads_the_name_of_the_addressed_country():
    """ADR 307: o terceiro rótulo do ponto de dados, ao lado do ano e do valor.
    O nome vem do código da morada, no idioma da resposta."""
    verifier._verify_enabled = True
    state = {
        **_estado_verificacao(
            [
                {
                    "placeholder": "v1",
                    "value": 57136,
                    "field": "country_name",
                    "source_tool_call_id": "call_1",
                    "country_code": "PRT",
                    "indicator_code": "AG.LND.FRLS.HA",
                    "year": "2025",
                }
            ]
        ),
        "locale": "en",
    }
    out = await verifier.run(state)
    assert out["cited_values"][0]["value"] == "Portugal"
    assert out["cited_values"][0]["verified"] is True


@pytest.mark.asyncio
async def test_country_name_of_a_country_not_in_the_turn_is_a_gap():
    """Um país que nenhum resultado trouxe não pode ser lido: fica lacuna."""
    verifier._verify_enabled = True
    state = _estado_verificacao(
        [{"placeholder": "v1", "value": 0, "field": "country_name", "country_code": "ZAF"}]
    )
    out = await verifier.run(state)
    assert out["cited_values"][0].get("unresolved") is True


@pytest.mark.asyncio
async def test_the_year_of_a_computed_value_comes_from_its_inputs():
    """ADR 312, D-09: "(ano {v2})" apontado ao cálculo, sem ano na morada, saía
    "(ano 0.000379)". Os inputs são todos de 2024."""
    verifier._verify_enabled = True
    state = {
        **_estado_verificacao(
            [
                {
                    "placeholder": "v2",
                    "value": 2024,
                    "field": "year",
                    "source_tool_call_id": "call_calc",
                    "country_code": "POL",
                }
            ]
        ),
        "final_answer": "0.000379 Mt por milhão de US$ (ano {v2}).",
        "tool_call_results": {
            "call_calc": {
                "output": 0.000379,
                "code": "...",
                "inputs_used": [
                    {"country_code": "POL", "indicator_code": "A", "year": "2024", "value": 1.0},
                    {"country_code": "POL", "indicator_code": "B", "year": "2024", "value": 2.0},
                ],
            }
        },
    }
    out = await verifier.run(state)
    assert out["cited_values"][0]["value"] == 2024


@pytest.mark.asyncio
async def test_with_the_year_in_its_own_placeholder_the_base_is_the_value():
    """ADR 318, N-08: "em {v1:year} foi de {v1}", com o v1 declarado 2014. A
    rede do ADR 144 fazia sair "foi de 2014"."""
    verifier._verify_enabled = True
    base = {
        "placeholder": "v1",
        "value": 2025,
        "field": "value",
        "e_o_valor": True,
        "source_tool_call_id": "call_1",
        "country_code": "PRT",
        "indicator_code": "AG.LND.FRLS.HA",
        "year": "2025",
    }
    ano = {**base, "placeholder": "v1_year", "field": "year", "e_o_valor": False}
    state = {
        **_estado_verificacao([base, ano]),
        "final_answer": "Em {v1_year} foram {v1} hectares.",
    }
    out = await verifier.run(state)
    valores = {c["placeholder"]: c["value"] for c in out["cited_values"]}
    assert valores == {"v1": 57136, "v1_year": 2025}
    assert out["verification"].reference_mismatch_count == 0


@pytest.mark.asyncio
async def test_country_name_from_an_earlier_turn_resolves():
    """ADR 319, T-12: "Só o maior" numa segunda volta, com os dados da primeira."""
    verifier._verify_enabled = True
    state = {
        **_estado_verificacao(
            [
                {
                    "placeholder": "v1_country",
                    "value": 0,
                    "field": "country_name",
                    "country_code": "BRA",
                }
            ]
        ),
        "final_answer": "{v1_country}.",
        "tool_call_results": {},
        "history_call_results": [
            {
                "call_old": {
                    "bundles": [
                        {"country_code": "BRA", "indicator_code": "X", "values": {"2019": 1.0}}
                    ]
                }
            }
        ],
        "locale": "pt",
    }
    out = await verifier.run(state)
    assert out["cited_values"][0]["value"] == "Brasil"


@pytest.mark.asyncio
async def test_a_part_copy_declares_nothing_so_it_is_never_a_mismatch():
    """ADR 319, M-14: {v1:last_year} herdava o valor declarado do pai (1990) e o
    verificador contava um desvio contra 2025 — `low_confidence` sobre o certo."""
    verifier._verify_enabled = True
    parte = {
        "placeholder": "v1_last_year",
        "value": 1990,
        "field": "last_year",
        "e_parte": True,
        "source_tool_call_id": "call_1",
        "country_code": "PRT",
        "indicator_code": "AG.LND.FRLS.HA",
    }
    state = {
        **_estado_verificacao([parte]),
        "final_answer": "até {v1_last_year}.",
        "tool_call_results": {
            "call_1": {
                "bundles": [
                    {
                        "indicator_code": "AG.LND.FRLS.HA",
                        "country_code": "PRT",
                        "values": {"1990": 1.0, "2025": 2.0},
                        "first_year": 1990,
                        "last_year": 2025,
                    }
                ]
            }
        },
    }
    out = await verifier.run(state)
    assert out["cited_values"][0]["value"] == 2025
    assert out["verification"].reference_mismatch_count == 0


def _bundle_pol() -> dict:
    return {
        "call_f": {
            "bundles": [
                {"indicator_code": "GHG", "country_code": "POL", "values": {"2024": 300.0}},
                {"indicator_code": "GDP", "country_code": "POL", "values": {"2024": 800000.0}},
            ]
        }
    }


def _calculada(valor: float, origem: str) -> dict:
    return {
        "placeholder": "v1",
        "value": valor,
        "kind": "computed",
        "verified": True,
        "source_tool_call_id": origem,
        "inputs": [
            {
                "source_tool_call_id": "call_f",
                "country_code": "POL",
                "indicator_code": i,
                "year": "2024",
            }
            for i in ("GHG", "GDP")
        ],
    }


def test_a_value_from_generated_code_the_library_cannot_redo_is_flagged():
    """ADR 329, D-09: emissões ÷ PIB por milhão de dólares — a escala não existe
    na biblioteca, e a conta saía `verified` igual a uma refeita pelo servidor."""
    resultados = {**_bundle_pol(), "call_ra": {"output": 375.0, "code": "x = ghg / gdp * 1e6"}}
    assert verifier._calculos_so_do_codigo([_calculada(375.0, "call_ra")], resultados) == [
        {"placeholder": "v1", "value": 375.0}
    ]


def test_a_value_from_generated_code_the_library_reproduces_is_not_flagged():
    resultados = {**_bundle_pol(), "call_ra": {"output": 0.000375, "code": "x = ghg / gdp"}}
    assert verifier._calculos_so_do_codigo([_calculada(0.000375, "call_ra")], resultados) == []


def test_a_value_from_the_compute_library_is_never_flagged():
    resultados = {
        **_bundle_pol(),
        "call_c": {"output": 375.0, "code": "#", "operation": "ratio"},
    }
    assert verifier._calculos_so_do_codigo([_calculada(375.0, "call_c")], resultados) == []


@pytest.mark.asyncio
async def test_restating_the_same_value_for_the_one_country_named_is_not_a_claim():
    """ADR 331, D-05: "foi de {v1} (ou seja, cerca de {v2}% ao ano); esse valor
    refere-se apenas a Cabo Verde" — o mesmo ponto, reformulado, e o aviso dizia
    "frases que comparam países" sobre uma frase com um país só."""
    verifier._verify_enabled = True
    citacao = {
        "value": 57136,
        "source_tool_call_id": "call_1",
        "country_code": "PRT",
        "indicator_code": "AG.LND.FRLS.HA",
        "year": "2025",
    }
    state = {
        **_estado_verificacao([{**citacao, "placeholder": "v1"}, {**citacao, "placeholder": "v2"}]),
        "final_answer": "Foi {v1} (ou seja, {v2} ha); refere-se apenas a Portugal.",
        "locale": "pt",
    }
    assert (await verifier.run(state))["verification"].cross_country_claims == []


@pytest.mark.asyncio
async def test_the_same_placeholder_written_twice_is_one_citation():
    """ADR 332, M-07: "a razão Polónia/Vietname é {v3} (ou seja, a Polónia emitiu
    cerca de {v3} vezes mais)" — um marcador, duas vezes. Saía como o mesmo número
    a fazer dois papéis."""
    verifier._verify_enabled = True
    state = _base_state(
        final_answer="A razão Polónia/Vietname é {v3} (ou seja, a Polónia emitiu {v3} vezes mais).",
        cited_values=[
            {
                "placeholder": "v3",
                "value": 1.6462261848453414,
                "source_tool_call_id": "call_ra",
                "kind": "computed",
            }
        ],
        tool_call_results={
            **_DOIS_PER_CAPITA,
            "call_ra": {"output": 1.6462261848453414, "code": "x = pol / vnm"},
        },
        locale="pt",
    )
    assert (await verifier.run(state))["verification"].cross_country_claims == []


@pytest.mark.asyncio
async def test_a_side_by_side_list_never_moves_a_value_to_the_other_country():
    """ADR 332, M-07: "Polónia {v1} e Viet Nam {v2}" — o v2 apontava para o
    Vietname, a frase só "nomeava" a Polónia (não reconhecia "Viet Nam"), e a
    reparação da ADR 170 trocou-o: "Viet Nam 9.524"."""
    verifier._verify_enabled = True
    state = _base_state(
        final_answer="Emissões per capita em 2024: Polónia {v1} e Viet Nam {v2}.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": 9.524,
                "source_tool_call_id": "call_1",
                "country_code": "POL",
                "year": "2024",
            },
            {
                "placeholder": "v2",
                "value": 5.785,
                "source_tool_call_id": "call_1",
                "country_code": "VNM",
                "year": "2024",
            },
        ],
        tool_call_results=_DOIS_PER_CAPITA,
        locale="pt",
    )
    out = await verifier.run(state)
    v2 = next(c for c in out["cited_values"] if c["placeholder"] == "v2")
    assert v2["country_code"] == "VNM" and v2["value"] == 5.78543407757655


def test_viet_nam_with_a_space_is_vietnam():
    assert verifier._countries_named_in("Polónia e Viet Nam em 2024", {"POL", "VNM"}, "pt") == {
        "POL",
        "VNM",
    }


# --- ADR 358: um número de um relatório, verificado contra o excerto ---------

_PESQUISA = {
    "s1": {
        "excerpts": [
            {
                "text": "The 2021 drought affected 3.81 million people and caused "
                "US$749 million in losses; 1,200,000 lacked safe water.",
                "document_title": "Angola Country Climate and Development Report",
            }
        ]
    }
}


def _do_relatorio(valor: float) -> ESGQueryState:
    verifier._verify_enabled = True
    return _base_state(
        final_answer="A seca afetou {v1} pessoas.",
        cited_values=[{"placeholder": "v1", "value": valor, "source_tool_call_id": "s1"}],
        tool_call_results=_PESQUISA,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("valor", [3810000, 3.81, 749000000, 1200000])
async def test_a_figure_written_in_the_cited_excerpt_resolves_to_the_document(valor):
    result = await verifier.run(_do_relatorio(valor))

    citado = result["cited_values"][0]
    assert not citado.get("unresolved")
    assert citado["from_document"] == "Angola Country Climate and Development Report"
    # Verificado contra o documento, não contra a API: não conta para a H1.
    assert result["verification"].verified_count == 0
    assert verifier.will_resolve(citado, _PESQUISA)


@pytest.mark.asyncio
async def test_a_figure_not_in_the_excerpt_stays_unresolved():
    result = await verifier.run(_do_relatorio(4100000))

    assert result["cited_values"][0].get("unresolved") is True
    assert not verifier.will_resolve(result["cited_values"][0], _PESQUISA)


def test_a_figure_from_another_tool_result_is_not_found_in_an_excerpt():
    """Só os excertos da chamada citada: um número de um fetch não serve."""
    citado = {"placeholder": "v1", "value": 3810000, "source_tool_call_id": "f1"}
    assert verifier._do_excerto(citado, {**_PESQUISA, "f1": {"output": 1}}) is None

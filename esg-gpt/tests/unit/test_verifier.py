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


# --- suspeita de troca numa comparação (ADR 171) -------------------------


def _comparacao(resposta: str, pares: list[tuple[str, float, str]]) -> dict:
    return _base_state(
        locale="pt",
        final_answer=resposta,
        cited_values=[
            {
                "placeholder": p,
                "value": v,
                "source_tool_call_id": "call_1",
                "year": 2023,
                "country_code": c,
            }
            for p, v, c in pares
        ],
        tool_call_results=_dois_paises(),
    )


def _trocas(report) -> list[dict]:
    return [d for d in report.reference_mismatches if d.get("reason") == "suspected_swap"]


@pytest.mark.asyncio
async def test_a_swapped_comparison_in_one_sentence_is_flagged():
    """A construção protege os VALORES mas não o EMPARELHAMENTO: dois números
    reais nos lugares trocados passavam como `verified`, porque a frase nomeia
    dois países e a verificação de país recusa adivinhar."""
    verifier._verify_enabled = True
    state = _comparacao(
        "Portugal tinha {v1}% de floresta e o Brasil tinha {v2}%.",
        [("v1", 58.98, "BRA"), ("v2", 36.16, "PRT")],
    )

    result = await verifier.run(state)

    assert len(_trocas(result["verification"])) == 2
    assert result["verification"].material_mismatch_count == 2


@pytest.mark.asyncio
async def test_a_correct_comparison_is_not_flagged():
    verifier._verify_enabled = True
    state = _comparacao(
        "Portugal tinha {v1}% de floresta e o Brasil tinha {v2}%.",
        [("v1", 36.16, "PRT"), ("v2", 58.98, "BRA")],
    )

    result = await verifier.run(state)

    assert _trocas(result["verification"]) == []
    assert result["verification"].material_mismatch_count == 0


@pytest.mark.asyncio
async def test_a_swap_across_clauses_is_repaired_not_just_flagged():
    """Com cada marcador na sua oração, a verificação de país já decide — e
    corrige. A suspeita por ordem é só para o que sobra."""
    verifier._verify_enabled = True
    state = _comparacao(
        "A área florestal em 2023: Portugal {v1}%; Brasil {v2}%.",
        [("v1", 58.98, "BRA"), ("v2", 36.16, "PRT")],
    )

    result = await verifier.run(state)

    assert result["verification"].country_repaired_count == 2
    assert [c["value"] for c in result["cited_values"]] == [36.16, 58.98]
    # E sem avisar sobre o que acabou de consertar: o valor declarado era o do
    # outro país, que é a evidência da reparação e não prova de frase errada.
    assert result["verification"].material_mismatch_count == 0


@pytest.mark.asyncio
async def test_a_single_placeholder_is_never_judged_by_order():
    """Com um marcador só, a verificação de país já decidiu; aplicar a ordem
    ali só acrescentaria falsos positivos."""
    verifier._verify_enabled = True
    state = _comparacao("No Brasil a área florestal era {v1}%.", [("v1", 58.98, "BRA")])

    result = await verifier.run(state)

    assert _trocas(result["verification"]) == []


@pytest.mark.asyncio
async def test_the_suspicion_never_rewrites_the_value():
    """A regra do país mais próximo tem contra-exemplos reais ("Entre Portugal e
    o Brasil, o primeiro tinha {v1}%"), por isso avisa e nunca reescreve: uma
    correção errada é um erro silencioso."""
    verifier._verify_enabled = True
    state = _comparacao(
        "Portugal tinha {v1}% de floresta e o Brasil tinha {v2}%.",
        [("v1", 58.98, "BRA"), ("v2", 36.16, "PRT")],
    )

    result = await verifier.run(state)

    assert [c["value"] for c in result["cited_values"]] == [58.98, 36.16]
    assert [c["country_code"] for c in result["cited_values"]] == ["BRA", "PRT"]


# --- afirmações que os NÚMEROS decidem (ADR 172) -------------------------


def _serie(valores: dict[str, float], indicador: str = "SL.UEM.TOTL.ZS") -> dict:
    return {
        "call_1": {
            "bundles": [{"indicator_code": indicador, "country_code": "ZAF", "values": valores}]
        }
    }


def _afirmacao(resposta: str, valores: dict, valor: float = 32.39, locale: str = "pt") -> dict:
    return _base_state(
        locale=locale,
        final_answer=resposta,
        cited_values=[
            {
                "placeholder": "v1",
                "value": valor,
                "source_tool_call_id": "call_1",
                "year": 2025,
                "country_code": "ZAF",
                "indicator_code": "SL.UEM.TOTL.ZS",
            }
        ],
        tool_call_results=_serie(valores),
    )


def _por_razao(report, razao: str) -> list[dict]:
    return [d for d in report.reference_mismatches if d.get("reason") == razao]


@pytest.mark.asyncio
async def test_a_direction_claim_the_data_contradicts_is_caught():
    """Não é uma adivinha: é o SINAL de uma diferença entre dois pontos de dados
    que o servidor tem. Se é conclusível a partir dos números, é verificável a
    partir dos números — a correção do utilizador à minha classificação."""
    verifier._verify_enabled = True
    state = _afirmacao("O desemprego subiu para {v1}%.", {"2024": 33.1, "2025": 32.39})

    result = await verifier.run(state)

    falsas = _por_razao(result["verification"], "false_direction_claim")
    assert len(falsas) == 1
    assert falsas[0]["claim"] == "increase"
    assert (falsas[0]["previous_year"], falsas[0]["previous_value"]) == (2024, 33.1)
    assert result["verification"].material_mismatch_count == 1


@pytest.mark.asyncio
async def test_a_true_direction_claim_is_left_alone():
    verifier._verify_enabled = True
    state = _afirmacao("O desemprego desceu para {v1}%.", {"2024": 33.1, "2025": 32.39})

    result = await verifier.run(state)

    assert _por_razao(result["verification"], "false_direction_claim") == []


@pytest.mark.asyncio
async def test_a_sentence_naming_another_year_is_skipped_not_judged():
    """ "subiu desde 2015" não é uma afirmação sobre o ano anterior: o ponto de
    comparação passa a ser ambíguo, e uma verificação ambígua não decide."""
    verifier._verify_enabled = True
    state = _afirmacao("O desemprego subiu para {v1}% desde 2015.", {"2024": 33.1, "2025": 32.39})

    result = await verifier.run(state)

    assert _por_razao(result["verification"], "false_direction_claim") == []
    assert result["verification"].direction_checks_skipped == 1


@pytest.mark.asyncio
async def test_a_language_without_reviewed_vocabulary_skips_the_check():
    """Uma lista de verbos gerada por tradução automática decidiria estados a
    partir de vocabulário que ninguém reviu. Saltar é contado."""
    verifier._verify_enabled = True
    state = _afirmacao(
        "A munkanélküliség {v1}%-ra emelkedett.", {"2024": 33.1, "2025": 32.39}, locale="hu"
    )

    result = await verifier.run(state)

    assert _por_razao(result["verification"], "false_direction_claim") == []
    assert result["verification"].direction_checks_skipped == 1


@pytest.mark.asyncio
async def test_a_ratio_claim_the_data_contradicts_is_caught():
    """ "quase o dobro do ano anterior" é aritmética sobre dois pontos que o
    servidor tem."""
    verifier._verify_enabled = True
    state = _afirmacao(
        "O desemprego foi {v1}%, quase o dobro do ano anterior.",
        {"2024": 33.1, "2025": 32.39},
    )

    result = await verifier.run(state)

    falsas = _por_razao(result["verification"], "false_ratio_claim")
    assert len(falsas) == 1
    assert falsas[0]["claimed_ratio"] == 2.0
    assert falsas[0]["actual_ratio"] == pytest.approx(0.979, abs=0.001)


@pytest.mark.asyncio
async def test_rhetorical_imprecision_is_accepted_when_the_claim_holds():
    """1.91 não é 2.0, e "quase o dobro" com 1.91 é honesto. A banda é larga de
    propósito: castigar a imprecisão de quem tem razão gastaria a atenção do
    leitor no caso bom."""
    verifier._verify_enabled = True
    state = _afirmacao(
        "O desemprego foi {v1}%, quase o dobro do ano anterior.",
        {"2024": 17.0, "2025": 32.39},
    )

    result = await verifier.run(state)

    assert _por_razao(result["verification"], "false_ratio_claim") == []


@pytest.mark.asyncio
async def test_a_half_claim_is_checked_the_same_way():
    verifier._verify_enabled = True
    state = _afirmacao(
        "O desemprego foi {v1}%, cerca de metade do ano anterior.",
        {"2024": 33.1, "2025": 32.39},
    )

    result = await verifier.run(state)

    assert len(_por_razao(result["verification"], "false_ratio_claim")) == 1

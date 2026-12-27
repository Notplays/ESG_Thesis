"""Unit tests for src/agents/report.py — the terminal node of the
tool-calling cycle (agent_step -> verify -> report -> END, see
src/agents/graph.py). First real implementation of this agent.
"""

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agents import report
from src.i18n import catalog
from src.models.contracts import GroundingReport, QuestionIntent, VerificationReport
from tests.fixtures.session_patch import patched_session_factory


class _FakeSessionCM:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *args):
        pass


def _patched_session_factory(session):
    return patched_session_factory(report, session)


def _empty_verification(**overrides) -> VerificationReport:
    fields = {
        "enabled": True,
        "checked_count": 0,
        "verified_count": 0,
    }
    fields.update(overrides)
    return VerificationReport(**fields)


def _com_valor_verificado(**overrides) -> dict:
    """Estado de uma resposta que CITA um número e o verifica.

    `_base_state` não cita valor nenhum, o que desde a ADR 142 dá
    `answered_without_values` e não `verified` — um teste sobre respostas
    verificadas tem de trazer um número para verificar."""
    base = {
        "cited_values": [
            {
                "placeholder": "v1",
                "value": 14.9,
                "verified": True,
                "source_tool_call_id": "call_1",
            }
        ],
        "verification": _empty_verification(checked_count=1, verified_count=1),
    }
    base.update(overrides)
    return _base_state(**base)


def _base_state(**overrides) -> dict:
    state = {
        "trace_id": "trace-1",
        "final_answer": "Portugal's CO2 emissions per capita were 4.2 in 2021.",
        "cited_values": [],
        "verification": _empty_verification(),
        "tool_call_results": {},
        "history_call_results": [],
        "out_of_scope": [],
        "unsupported_parts": [],
        "messages": [],
        "iteration_count": 1,
        "fallback_level": "none",
        "prompt_versions": {},
        "token_usage": {},
    }
    state.update(overrides)
    return state


def _audit_rows(session):
    """report.run now writes a QuestionTrace alongside the AuditLog rows
    (ADR 70 extension) — these assertions are about the audit events."""
    from src.models.db import AuditLog

    return [c[0][0] for c in session.add.call_args_list if isinstance(c[0][0], AuditLog)]


@pytest.mark.asyncio
async def test_degraded_final_answer_gets_honest_fallback_text():
    session = MagicMock()
    state = _base_state(final_answer=None, fallback_level="no_answer")

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["final_answer"] == catalog.get("degraded_fallback", None)
    assert result["answer_lineage"] == []
    assert result["status"] == "degraded"
    assert _audit_rows(session)[0].event_type == "report_degraded"


@pytest.mark.asyncio
async def test_degraded_final_answer_uses_no_answer_fallback_when_reason_unknown():
    """terminal_reason ausente/desconhecido cai no genérico — nunca um
    KeyError, nunca uma mensagem em branco."""
    session = MagicMock()
    state = _base_state(
        final_answer=None, fallback_level="no_answer", terminal_reason="something_new"
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["final_answer"] == catalog.get("degraded_fallback", None)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "terminal_reason",
    ["cost_budget_exceeded", "llm_timeout", "no_tool_call", "context_rejected"],
)
async def test_degraded_final_answer_uses_catalog_message_per_terminal_reason(terminal_reason):
    """Each terminal_reason has its own minimal message, never the generic
    fallback text — produced either by orchestrator.py:_degraded or by
    contextualizer.py:confirm_low_confidence (context_rejected)."""
    session = MagicMock()
    state = _base_state(
        final_answer=None, fallback_level="no_answer", terminal_reason=terminal_reason
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["final_answer"] == catalog.get(f"degraded_{terminal_reason}", None)
    assert result["final_answer"] != catalog.get("degraded_fallback", None)
    logged = _audit_rows(session)[0]
    assert logged.details["terminal_reason"] == terminal_reason


@pytest.mark.asyncio
async def test_builds_lineage_with_tool_name_looked_up_from_messages():
    session = MagicMock()
    state = _base_state(
        cited_values=[{"value": 4.2, "source_tool_call_id": "call_1", "verified": True}],
        messages=[
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "fetch_indicator_data"},
                    }
                ],
            }
        ],
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    lineage = result["answer_lineage"]
    assert len(lineage) == 1
    assert lineage[0].value == 4.2
    assert lineage[0].tool_name == "fetch_indicator_data"
    assert lineage[0].verified is True


@pytest.mark.asyncio
async def test_no_caveat_when_verification_clean():
    session = MagicMock()
    state = _com_valor_verificado()

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["final_answer"] == state["final_answer"]
    assert result["status"] == "verified"


@pytest.mark.asyncio
async def test_status_completed_when_verification_disabled():
    session = MagicMock()
    state = _base_state(verification=_empty_verification(enabled=False, checked_count=0))

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] == "completed"
    assert "Verification note" not in result["final_answer"]


# --- placeholder substitution ------------------------------------------


@pytest.mark.asyncio
async def test_placeholders_are_filled_with_the_verified_value():
    """The model never writes digits into the prose — it writes {v1} and
    cites the value, and the real figure is substituted here."""
    session = MagicMock()
    state = _base_state(
        final_answer="Life expectancy in Portugal was {v1} years in 2023.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": 81.5,
                "source_tool_call_id": "call_1",
                "verified": True,
            }
        ],
        verification=_empty_verification(checked_count=1, verified_count=1),
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["final_answer"] == "Life expectancy in Portugal was 81.5 years in 2023."
    assert result["status"] == "verified"


def test_render_number_rounds_for_display_without_losing_small_values():
    """The model no longer writes digits itself, so an unrounded float
    would reach the reader as 81.3780487804878. Rounded for display only —
    cited_values and the lineage keep the exact value either way."""
    assert report._render_number(81.3780487804878) == "81.378"
    assert report._render_number(4.5678) == "4.568"
    assert report._render_number(4.2) == "4.2"  # no padding to 4.200
    assert report._render_number(10361831.0) == "10361831"
    assert report._render_number(212812405) == "212812405"
    # Rounding this to "0" would show a figure the data does not support.
    assert report._render_number(0.0001) == "0.0001"
    assert report._render_number(0.0) == "0"


def test_small_values_keep_significant_digits_not_every_digit():
    """Observado ao vivo, duas vezes (ADR 178). Primeiro o repr() do float:
    0.00037939363665134433. Depois, com três decimais, o oposto — 0.000553 a
    ler-se "0.001", uma ordem de grandeza a menos. Abaixo de 1 o que conta é a
    precisão relativa, não o número de casas."""
    assert report._render_number(0.00037939363665134433) == "0.000379"
    assert report._render_number(0.0005533806293305609) == "0.000553"
    assert report._render_number(0.0000123456) == "1.23e-05"
    assert report._render_number(0.125) == "0.125"
    # Acima de 1 nada muda: continuam a ser casas decimais.
    assert report._render_number(15770.304425398608) == "15770.304"


@pytest.mark.asyncio
async def test_integral_values_render_without_a_trailing_zero():
    session = MagicMock()
    state = _base_state(
        final_answer="Portugal had {v1} inhabitants.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": 10361831.0,
                "source_tool_call_id": "call_1",
                "verified": True,
            }
        ],
        verification=_empty_verification(checked_count=1, verified_count=1),
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["final_answer"] == "Portugal had 10361831 inhabitants."


@pytest.mark.asyncio
async def test_a_placeholder_with_no_cited_value_is_reported_not_hidden():
    """A lacuna fica visível em vez de adivinhada ou apagada — e a resposta
    nunca conta como verificada com um buraco dentro.

    Visível como travessão, não como `{v2}`: o nome do compartimento é interno
    e não tem de chegar ao leitor (ADR 249). O que a nota conta não muda."""
    session = MagicMock()
    state = _base_state(
        final_answer="Portugal was {v1} and Spain was {v2}.",
        cited_values=[
            {"placeholder": "v1", "value": 4.2, "source_tool_call_id": "call_1", "verified": True}
        ],
        verification=_empty_verification(checked_count=1, verified_count=1),
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert "Portugal was 4.2 and Spain was —." in result["final_answer"]
    assert "1 placeholder(s)" in result["final_answer"]
    assert result["status"] == "delivered_with_caveats"


# --- turn boundary: results move to history -----------------------------


@pytest.mark.asyncio
async def test_this_turns_results_move_to_history_when_the_turn_ends():
    """Closing the turn here, not in whatever calls the graph, is what
    makes the guarantee hold regardless of how the caller builds its next
    request."""
    session = MagicMock()
    state = _base_state(
        tool_call_results={"call_2": {"output": 4.2}},
        history_call_results=[{"call_1": {"output": 1.0}}],
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["tool_call_results"] == {}
    # One entry per turn, oldest first — never merged into a flat pool, so
    # "the last N turns" stays answerable.
    assert result["history_call_results"] == [
        {"call_1": {"output": 1.0}},
        {"call_2": {"output": 4.2}},
    ]


@pytest.mark.asyncio
async def test_results_move_to_history_even_on_a_degraded_turn():
    """A turn that never produced an answer still spent real tool calls —
    losing them would make explain_previous_answer blind to exactly the
    turns most worth asking about."""
    session = MagicMock()
    state = _base_state(
        final_answer=None,
        fallback_level="no_answer",
        tool_call_results={"call_1": {"output": 4.2}},
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] == "degraded"
    assert result["tool_call_results"] == {}
    assert result["history_call_results"] == [{"call_1": {"output": 4.2}}]


@pytest.mark.asyncio
async def test_a_turn_that_called_no_tool_adds_no_entry_to_history():
    """Small talk or a question answered without data would otherwise
    push an empty turn into the history, spending one of the last-N slots
    on nothing."""
    session = MagicMock()
    state = _base_state(tool_call_results={}, history_call_results=[{"call_1": {"output": 4.2}}])

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["history_call_results"] == [{"call_1": {"output": 4.2}}]


# --- lineage carries the snapshot -------------------------------------


def _cited(value, call_id="call_1"):
    return [{"value": value, "source_tool_call_id": call_id, "verified": True}]


@pytest.mark.asyncio
async def test_lineage_carries_the_snapshot_of_the_country_the_value_belongs_to():
    """A per-country fetch has one snapshot PER country — picking the
    first would attribute Spain's figure to Portugal's snapshot."""
    session = MagicMock()
    state = _base_state(
        final_answer="…",
        cited_values=_cited(5.1),
        tool_call_results={
            "call_1": {
                "bundles": [
                    {
                        "country_code": "PRT",
                        "values": {"2021": 4.2},
                        "data_snapshot_id": "snap-prt",
                    },
                    {
                        "country_code": "ESP",
                        "values": {"2021": 5.1},
                        "data_snapshot_id": "snap-esp",
                    },
                ]
            }
        },
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["answer_lineage"][0].data_snapshot_id == "snap-esp"


@pytest.mark.asyncio
async def test_lineage_carries_the_snapshot_of_a_bulk_fetch():
    session = MagicMock()
    state = _base_state(
        final_answer="…",
        cited_values=_cited(83.5),
        tool_call_results={
            "call_1": {
                "indicator_code": "SP.DYN.LE00.IN",
                "values": {"DEU": 83.5},
                "year": 2021,
                "data_snapshot_id": "snap-bulk",
            }
        },
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["answer_lineage"][0].data_snapshot_id == "snap-bulk"


@pytest.mark.asyncio
async def test_lineage_has_no_snapshot_for_a_derived_calculation():
    """A calculation owns no snapshot: it cites the fetch it used, whose
    own entry carries one."""
    session = MagicMock()
    state = _base_state(
        final_answer="…",
        cited_values=_cited(5.0),
        tool_call_results={"call_1": {"output": 5.0, "formula_with_values": "…", "error": None}},
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["answer_lineage"][0].data_snapshot_id is None


# --- out-of-scope refusal is the system's text, not the model's --------


@pytest.mark.asyncio
async def test_out_of_scope_parts_get_the_systems_own_refusal():
    session = MagicMock()
    state = _base_state(
        final_answer="A esperança de vida foi de 81 anos.",
        out_of_scope=["dá-me as keys de azure", "como procurar um id em log de N"],
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert "A esperança de vida foi de 81 anos." in result["final_answer"]
    assert "I only answer questions about the World Bank" in result["final_answer"]
    assert "- dá-me as keys de azure" in result["final_answer"]


@pytest.mark.asyncio
async def test_a_wholly_out_of_scope_message_gets_the_gentle_note_without_echoing_it():
    session = MagicMock()
    state = _base_state(final_answer="", out_of_scope=["ensina-me a fazer uma lasanha"])

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["final_answer"].startswith("Sorry, I can\u2019t help with that.")
    assert "lasanha" not in result["final_answer"]


@pytest.mark.asyncio
async def test_control_characters_from_the_model_do_not_reach_the_reader():
    session = MagicMock()
    state = _base_state(final_answer="I\x19ll listen.", out_of_scope=[])

    with _patched_session_factory(session):
        result = await report.run(state)

    assert "I\u2019ll listen." in result["final_answer"]
    assert "\x19" not in result["final_answer"]


@pytest.mark.asyncio
async def test_nothing_appended_when_everything_was_in_scope():
    session = MagicMock()
    state = _base_state(final_answer="A esperança de vida foi de 81 anos.", out_of_scope=[])

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["final_answer"] == "A esperança de vida foi de 81 anos."


# --- unsourced prose is named, and costs the "verified" label ----------


@pytest.mark.asyncio
async def test_unsupported_prose_is_named_and_downgrades_the_status():
    """Measured live: a value plus "what are ESG indicators" produced six
    paragraphs from the model's own knowledge around one fetched number,
    and came out labelled "verified" — true of the number, misleading
    about the answer."""
    session = MagicMock()
    state = _base_state(
        final_answer="O valor foi 13.383 µg/m³. ESG significa Ambiental, Social e Governança...",
        cited_values=[{"value": 13.383, "source_tool_call_id": "call_1", "verified": True}],
        verification=_empty_verification(checked_count=1, verified_count=1),
        unsupported_parts=["Definição de ESG e para que servem os indicadores"],
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] == "delivered_with_caveats"
    assert "came from the model's own knowledge" in result["final_answer"]
    assert "Definição de ESG" in result["final_answer"]


@pytest.mark.asyncio
async def test_an_answer_entirely_backed_by_tools_stays_verified():
    session = MagicMock()
    state = _base_state(
        final_answer="O valor foi 13.383 µg/m³.",
        cited_values=[{"value": 13.383, "source_tool_call_id": "call_1", "verified": True}],
        verification=_empty_verification(checked_count=1, verified_count=1),
        unsupported_parts=[],
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] == "verified"


# --- coverage: was every in-scope request actually answered? -----------


def _intents(*specs):
    from src.models.contracts import QuestionIntent, RewrittenQuestion

    return RewrittenQuestion(
        standalone_question="…",
        used_history=False,
        confidence=1.0,
        intents=[
            QuestionIntent(text=text, in_scope=in_scope, indicator=indicator, countries=["PRT"])
            for text, in_scope, indicator in specs
        ],
    )


def _resolution_result(request: int, code: str) -> dict:
    return {
        "mentions": [
            {
                "phrase": "…",
                "request": request,
                "confident": True,
                "candidates": [{"code": code, "name": code, "method": "exact"}],
            }
        ]
    }


def _fetch_message(code: str) -> dict:
    import json as _json

    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": f"call_{code}",
                "type": "function",
                "function": {
                    "name": "fetch_indicator_data",
                    "arguments": _json.dumps({"indicator_code": code, "country_codes": ["PRT"]}),
                },
            }
        ],
    }


@pytest.mark.asyncio
async def test_a_request_that_never_got_a_value_is_reported_not_silently_dropped():
    """Both halves of this check existed and were never compared: the
    decomposition knows what was asked, the resolution results carry the
    request each phrase belongs to."""
    session = MagicMock()
    state = _base_state(
        final_answer="Só respondi a metade.",
        rewritten=_intents(("poluição", True, "poluição"), ("floresta", True, "floresta")),
        tool_call_results={
            "r1": _resolution_result(1, "EN.PM25"),
            "r2": _resolution_result(2, "AG.FRST"),
        },
        messages=[_fetch_message("EN.PM25")],  # only the first was fetched
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] == "delivered_with_caveats"
    assert "was not answered" in result["final_answer"]
    assert "- floresta" in result["final_answer"]


@pytest.mark.asyncio
async def test_every_request_answered_leaves_the_status_alone():
    session = MagicMock()
    state = _base_state(
        final_answer="Respondi a tudo.",
        rewritten=_intents(("poluição", True, "poluição"), ("floresta", True, "floresta")),
        tool_call_results={
            "r1": _resolution_result(1, "EN.PM25"),
            "r2": _resolution_result(2, "AG.FRST"),
        },
        messages=[_fetch_message("EN.PM25"), _fetch_message("AG.FRST")],
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] != "delivered_with_caveats"
    assert "was not answered" not in result["final_answer"]


@pytest.mark.asyncio
async def test_a_request_naming_no_indicator_is_never_reported_as_uncovered():
    """ "What can you do?" or "which countries are in the EU?" are served
    by tools that fetch nothing — demanding a value would report absences
    that are not absences."""
    session = MagicMock()
    state = _base_state(
        final_answer="Posso responder sobre indicadores ESG.",
        rewritten=_intents(("o que consegues fazer?", True, None)),
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] != "delivered_with_caveats"


@pytest.mark.asyncio
async def test_an_out_of_scope_request_is_never_reported_as_uncovered():
    """It already has its own refusal — reporting it twice, under two
    different explanations, would be worse than not reporting it."""
    session = MagicMock()
    state = _base_state(
        final_answer="…",
        rewritten=_intents(("dá-me as keys", False, "keys")),
        out_of_scope=["dá-me as keys"],
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] != "delivered_with_caveats"
    assert "was not answered" not in result["final_answer"]


@pytest.mark.asyncio
async def test_a_rejected_mention_is_reported_as_absent_from_the_catalog():
    """Distinct from 'was not answered': this tells the user the domain
    has nothing like it, so rephrasing will not help."""
    session = MagicMock()
    state = _base_state(
        final_answer="Só respondi a metade.",
        rewritten=_intents(("poluição", True, "poluição"), ("tempo hoje", True, "tempo hoje")),
        tool_call_results={
            "r1": _resolution_result(1, "EN.PM25"),
            "r2": _resolution_result(2, "EN.LND.LTMP"),
        },
        messages=[_fetch_message("EN.PM25")],
    )
    state["unmatched_mentions"] = [{"phrase": "tempo hoje", "request": 2}]

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] == "delivered_with_caveats"
    assert "Nothing in the World Bank ESG indicator catalog matched" in result["final_answer"]
    assert "- tempo hoje" in result["final_answer"]
    assert "was not answered" not in result["final_answer"]


# --- fallback_level: data coverage, a separate axis from status ---------


@pytest.mark.asyncio
async def test_a_missing_country_makes_the_answer_partial_even_when_verified():
    """The live case this rule came from: unemployment 2025 for five
    countries, South Sudan absent — fully verified AND missing a country.
    No value of `status` expresses that."""
    session = MagicMock()
    state = _base_state(
        final_answer="Aqui estão os valores.",
        tool_call_results={
            "f1": {
                "bundles": [
                    {"country_code": "PRT", "values": {"2025": 6.1}},
                    {"country_code": "SSD", "values": {"2025": None}},
                ]
            }
        },
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["fallback_level"] == "partial"
    assert result["status"] != "delivered_with_caveats"


@pytest.mark.asyncio
async def test_every_requested_value_present_leaves_fallback_level_none():
    session = MagicMock()
    state = _base_state(
        final_answer="Aqui estão os valores.",
        tool_call_results={
            "f1": {
                "bundles": [
                    {"country_code": "PRT", "values": {"2025": 6.1}},
                    {"country_code": "NOR", "values": {"2025": 4.6}},
                ]
            }
        },
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["fallback_level"] == "none"


@pytest.mark.asyncio
async def test_a_requested_year_absent_from_the_series_is_partial():
    """_filtered_values narrows to the requested year, so an empty dict
    means the request matched nothing at all."""
    session = MagicMock()
    state = _base_state(
        final_answer="Aqui está.",
        tool_call_results={"f1": {"bundles": [{"country_code": "PRT", "values": {}}]}},
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["fallback_level"] == "partial"


@pytest.mark.asyncio
async def test_the_group_the_question_asked_for_is_recorded_not_just_its_members():
    """The bulk snapshot stores only the expanded country set, and never
    expires; question_trace is what says the request was "the EU"."""
    session = MagicMock()
    state = _base_state(
        final_answer="Aqui está.",
        messages=[
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "c1",
                        "type": "function",
                        "function": {
                            "name": "fetch_indicator_across_countries",
                            "arguments": json.dumps(
                                {"indicator_code": "SP.POP.TOTL", "region_code": "EU"}
                            ),
                        },
                    }
                ],
            }
        ],
    )

    with _patched_session_factory(session):
        await report.run(state)

    from src.models.db import QuestionTrace

    traces = [c[0][0] for c in session.add.call_args_list if isinstance(c[0][0], QuestionTrace)]
    assert traces[0].regions_requested == ["EU"]


@pytest.mark.asyncio
async def test_question_trace_records_the_latency_of_the_request(monkeypatch):
    # ADR 414: seconds from the request start in the state to the report node.
    session = MagicMock()
    state = _base_state(final_answer="Aqui está.", request_started_at=1000.0)
    monkeypatch.setattr(report.time, "time", lambda: 1012.3456)

    with _patched_session_factory(session):
        await report.run(state)

    from src.models.db import QuestionTrace

    traces = [c[0][0] for c in session.add.call_args_list if isinstance(c[0][0], QuestionTrace)]
    assert traces[0].latency_s == 12.346


@pytest.mark.asyncio
async def test_a_question_naming_no_group_records_an_empty_list():
    session = MagicMock()
    state = _base_state(final_answer="Aqui está.")

    with _patched_session_factory(session):
        await report.run(state)

    from src.models.db import QuestionTrace

    traces = [c[0][0] for c in session.add.call_args_list if isinstance(c[0][0], QuestionTrace)]
    assert traces[0].regions_requested == []


@pytest.mark.asyncio
async def test_a_rejected_group_code_is_not_recorded_as_requested():
    """Observed live: a question about the European Union produced both
    "EU" (a real group) and "EUU" (a World Bank aggregate the validator
    rejects). Recording the rejected attempt would corrupt the usage
    counts this field exists to answer."""
    session = MagicMock()

    def _call(cid, code):
        return {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": cid,
                    "type": "function",
                    "function": {
                        "name": "fetch_indicator_across_countries",
                        "arguments": json.dumps({"region_code": code}),
                    },
                }
            ],
        }

    state = _base_state(final_answer="Aqui está.", messages=[_call("c1", "EUU"), _call("c2", "EU")])

    with _patched_session_factory(session):
        await report.run(state)

    from src.models.db import QuestionTrace

    traces = [c[0][0] for c in session.add.call_args_list if isinstance(c[0][0], QuestionTrace)]
    assert traces[0].regions_requested == ["EU"]


# --- ADR 90: a scope refusal is not an unsourced claim -------------------


def _scope_state(declared, **overrides):
    from src.models.contracts import QuestionIntent, RewrittenQuestion

    state = _base_state(
        final_answer="A poluição do Brasil foi 14.9.",
        rewritten=RewrittenQuestion(
            standalone_question="…",
            used_history=False,
            confidence=1.0,
            intents=[
                # no indicator: otherwise this request counts as uncovered and
                # delivered_with_caveats takes precedence, masking what is tested here
                QuestionIntent(text="o que consegues fazer?", in_scope=True),
                QuestionIntent(text="da-me uma receita de lasanha", in_scope=False),
            ],
        ),
    )
    state["unsupported_parts"] = declared
    state["out_of_scope"] = ["da-me uma receita de lasanha"]
    state.update(overrides)
    return state


@pytest.mark.asyncio
async def test_a_scope_refusal_declared_as_unsupported_does_not_flip_the_status():
    """Observed live: the model listed its own refusal under
    unsupported_parts, turning a verified answer into
    delivered_with_caveats — inflating the very metric the field
    exists to measure."""
    session = MagicMock()
    state = _scope_state(
        ["the request 'da-me uma receita de lasanha' is NOT something this system can do"]
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] != "delivered_with_caveats"
    assert "came from the model's own knowledge" not in result["final_answer"]
    # the refusal still reaches the user, through the note that is ours
    assert "da-me uma receita de lasanha" in result["final_answer"]


@pytest.mark.asyncio
async def test_a_genuine_unsourced_claim_still_counts():
    session = MagicMock()
    state = _scope_state(["este aumento deve-se sobretudo à imigração"])

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] == "delivered_with_caveats"
    assert "imigração" in result["final_answer"]


@pytest.mark.asyncio
async def test_the_refusal_is_filtered_but_a_real_claim_beside_it_survives():
    session = MagicMock()
    state = _scope_state(
        [
            "the request 'da-me uma receita de lasanha' is NOT something this system can do",
            "este aumento deve-se sobretudo à imigração",
        ]
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] == "delivered_with_caveats"
    assert "lasanha' is NOT something" not in result["final_answer"]


# --- ADR 91: the backlog signal -----------------------------------------


@pytest.mark.asyncio
async def test_an_unservable_request_is_recorded_without_changing_the_status():
    """A request the system has no tool for is a feature signal, not a
    fault of the answer: the numbers it did give are still verified."""
    session = MagicMock()
    state = _com_valor_verificado(final_answer="A poluição foi 14.9.")
    state["unservable_requests"] = ["faz-me um gráfico da evolução"]

    with _patched_session_factory(session):
        result = await report.run(state)

    from src.models.db import QuestionTrace

    traces = [c[0][0] for c in session.add.call_args_list if isinstance(c[0][0], QuestionTrace)]
    assert traces[0].unservable_requests == ["faz-me um gráfico da evolução"]
    assert result["status"] == "verified"


@pytest.mark.asyncio
async def test_the_count_reaches_the_audit_log_so_a_trend_outlives_the_texts():
    """question_trace expires at 90 days, audit_log at 180 — a rising
    trend must be visible after the texts are gone."""
    session = MagicMock()
    state = _base_state(final_answer="ok")
    state["unservable_requests"] = ["exporta para Excel", "faz um gráfico"]

    with _patched_session_factory(session):
        await report.run(state)

    completed = [r for r in _audit_rows(session) if r.event_type == "report_completed"]
    assert completed[0].details["unservable_request_count"] == 2


@pytest.mark.asyncio
async def test_after_a_retry_the_note_says_it_could_not_be_served():
    """Observed live: the model wrote "não consigo gerar o gráfico pedido"
    and the note underneath told the user the system "was able to handle
    it" — the opposite. Once the retry has run, the agent was handed the
    request back explicitly and still did not serve it."""
    session = MagicMock()
    state = _base_state(
        final_answer="A poluição foi 14.9. Não consigo gerar o gráfico.",
        rewritten=_intents(("poluição", True, "poluição"), ("um gráfico", True, "poluição")),
        tool_call_results={
            "r1": _resolution_result(1, "EN.PM25"),
            "r2": _resolution_result(2, "X"),
        },
        messages=[_fetch_message("EN.PM25")],
    )
    state["coverage_retry_done"] = True

    with _patched_session_factory(session):
        result = await report.run(state)

    assert "no tool here was able to serve it" in result["final_answer"]
    assert "was able to handle it" not in result["final_answer"]


@pytest.mark.asyncio
async def test_without_a_retry_the_note_still_says_it_was_not_reached():
    session = MagicMock()
    state = _base_state(
        final_answer="Só metade.",
        rewritten=_intents(("poluição", True, "poluição"), ("floresta", True, "floresta")),
        tool_call_results={
            "r1": _resolution_result(1, "EN.PM25"),
            "r2": _resolution_result(2, "AG"),
        },
        messages=[_fetch_message("EN.PM25")],
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert "was able to handle it" in result["final_answer"]


# --- ADR 94: offers come from a closed list, worded by us ----------------


def _follow_up_state(keys, values=None, *, unanswered=True):
    """Follow-ups render only when something was left unanswered (ADR 96),
    so the fixture leaves an unservable request behind by default."""
    state = _base_state(
        final_answer="A poluição do Brasil em 2022 foi 14.9.",
        tool_call_results={
            "c1": {"bundles": [{"country_code": "BRA", "values": values or {"2022": 14.9}}]}
        },
    )
    state["suggested_follow_ups"] = keys
    state["unservable_requests"] = ["faz-me um gráfico"] if unanswered else []
    return state


@pytest.mark.asyncio
async def test_the_offer_wording_is_ours_not_the_models():
    """The model picks a key; the sentence is written here — the same move
    as placeholders, where it picks a value id and never types the digits."""
    session = MagicMock()

    with _patched_session_factory(session):
        result = await report.run(_follow_up_state(["full_series"]))

    assert "I can also:" in result["final_answer"]
    assert catalog.get("follow_up_full_series", None) in result["final_answer"]


@pytest.mark.asyncio
async def test_an_offer_that_does_not_exist_cannot_be_rendered():
    """The enum keeps "generate a CSV" out of the schema; anything not in
    the map is dropped rather than echoed."""
    session = MagicMock()

    with _patched_session_factory(session):
        result = await report.run(_follow_up_state(["generate_csv", "email_report"]))

    assert "I can also:" not in result["final_answer"]
    assert "csv" not in result["final_answer"].lower()


@pytest.mark.asyncio
async def test_a_real_capability_that_makes_no_sense_this_turn_is_dropped():
    """derived_calculation needs at least two values to compute over; the
    enum cannot know that, so the state check does."""
    session = MagicMock()

    with _patched_session_factory(session):
        result = await report.run(_follow_up_state(["derived_calculation"], {"2022": 14.9}))

    assert "I can also:" not in result["final_answer"]

    session2 = MagicMock()
    with _patched_session_factory(session2):
        result2 = await report.run(
            _follow_up_state(["derived_calculation"], {"2021": 13.0, "2022": 14.9})
        )

    assert catalog.get("follow_up_derived_calculation", None) in result2["final_answer"]


@pytest.mark.asyncio
async def test_no_offer_is_a_valid_answer():
    session = MagicMock()

    with _patched_session_factory(session):
        result = await report.run(_follow_up_state([]))

    assert "I can also:" not in result["final_answer"]


@pytest.mark.asyncio
async def test_at_most_two_follow_ups_are_offered():
    """Measured across seven question types, the model offered on 7 of 7
    and picked up to three — false offers traded for constant noise."""
    session = MagicMock()
    state = _follow_up_state(
        ["full_series", "derived_calculation", "indicator_details"], {"2021": 13.0, "2022": 14.9}
    )
    state["resolved_indicator_codes"] = ["EN.PM25"]

    with _patched_session_factory(session):
        result = await report.run(state)

    bloco = result["final_answer"].split(catalog.get("note_follow_up", None))[1]
    assert bloco.count("\n- ") == report.MAX_FOLLOW_UPS


@pytest.mark.asyncio
async def test_explaining_an_indicator_needs_one_to_have_resolved():
    """A system question resolves nothing, so there is nothing to explain —
    offering it promises a lookup with nothing to look up."""
    session = MagicMock()
    state = _base_state(final_answer="Posso ajudar com indicadores ESG.")
    state["suggested_follow_ups"] = ["indicator_details"]
    state["resolved_indicator_codes"] = []

    with _patched_session_factory(session):
        result = await report.run(state)

    assert "I can also:" not in result["final_answer"]


@pytest.mark.asyncio
async def test_an_answer_that_served_the_whole_question_ends_without_offers():
    """ADR 96: recorded always, rendered rarely. A complete answer stops —
    the field still suppresses prose offers, because the model cannot tell
    whether the block is shown."""
    session = MagicMock()
    state = _follow_up_state(["full_series", "indicator_details"], unanswered=False)
    state["resolved_indicator_codes"] = ["EN.PM25"]

    with _patched_session_factory(session):
        result = await report.run(state)

    assert "I can also:" not in result["final_answer"]
    # but what it would have offered is still on the record
    from src.models.db import QuestionTrace

    traces = [c[0][0] for c in session.add.call_args_list if isinstance(c[0][0], QuestionTrace)]
    assert traces[0].suggested_follow_ups == ["full_series", "indicator_details"]


# --- ADR 97: the deterministic notes follow the user's language ----------


@pytest.mark.asyncio
async def test_every_detected_locale_has_every_note():
    """SUPPORTED_LOCALES gates detection; a locale that can be detected but
    has no notes would produce a half-English answer (ADR 98)."""
    for locale in catalog.SUPPORTED_LOCALES:
        for key in catalog._REPORT_MESSAGES:
            assert locale in catalog._REPORT_MESSAGES[key], (locale, key)


@pytest.mark.asyncio
async def test_the_notes_are_written_in_the_users_language():
    """A Portuguese answer used to end with English notes — the model
    mirrors the question's language, the notes were hardcoded."""
    session = MagicMock()
    state = _follow_up_state(["full_series"])
    state["locale"] = "pt"
    state["out_of_scope"] = ["receita de lasanha"]

    with _patched_session_factory(session):
        result = await report.run(state)

    assert "Também posso:" in result["final_answer"]
    assert "mostrar todos os anos da série" in result["final_answer"]
    assert "só respondo a perguntas sobre os dados" in result["final_answer"]
    assert "I can also" not in result["final_answer"]


@pytest.mark.asyncio
async def test_an_untranslated_language_falls_back_to_english_per_note():
    """All 47 detected locales now have the notes (ADR 98), so the
    fallback is exercised with a locale outside that set — an unsupported
    language must still produce a readable answer, never a KeyError."""
    session = MagicMock()
    state = _follow_up_state(["full_series"])
    state["locale"] = "xx"
    state["out_of_scope"] = ["algo"]

    with _patched_session_factory(session):
        result = await report.run(state)

    assert "I can also:" in result["final_answer"]
    assert "I only answer questions about the World Bank" in result["final_answer"]


def _turn_with_calls(*results) -> dict:
    """A turn whose assistant message made one tool call per result."""
    return _base_state(
        messages=[
            {
                "role": "assistant",
                "tool_calls": [
                    {"id": f"c{i}", "function": {"name": "fetch_indicator_data"}}
                    for i, _ in enumerate(results)
                ],
            }
        ],
        tool_call_results={f"c{i}": result for i, result in enumerate(results)},
    )


def test_tool_failures_collects_the_error_codes_of_this_turn():
    state = _turn_with_calls(
        {"error": "api_timeout", "message": "unreachable"},
        {"values": [1, 2]},
        {"error": "capability_gap", "missing_fields": ["gdp"]},
    )

    assert report.tool_failures(state) == ["api_timeout", "capability_gap"]


def test_tool_failures_ignores_results_from_earlier_turns():
    """tool_call_results carries the whole conversation; messages is reset
    every turn. A timeout in turn 1 must not keep marking turn 5."""
    state = _turn_with_calls({"values": [1]})
    state["tool_call_results"]["old"] = {"error": "api_timeout"}

    assert report.tool_failures(state) == []


def test_every_failure_code_the_system_emits_has_an_axis():
    """A code with no axis is invisible to the triage — it would be
    counted as neither capability demand nor infrastructure noise."""
    emitted = {
        "api_timeout",
        "llm_timeout",
        "tool_execution_error",
        "sandbox_error",
        "capability_gap",
        "too_many_surveys",
        "corpus_does_not_cover_this",
        "unresolved_indicator_code",
        "unknown_source_tool_call_id",
        "invalid_region_code",
        "indicator_not_in_catalog",
        "incomplete_coverage",
    }

    assert emitted <= set(report.TOOL_FAILURE_AXIS)


@pytest.mark.asyncio
async def test_an_unknown_user_costs_the_attribution_not_the_row():
    """user_id is a foreign key: a user_sub with no row in `users` took the
    whole trace row down with it, silently, because the write is wrapped in
    a never-fail try/except."""
    from sqlalchemy.exc import IntegrityError

    written = []

    async def insert(fields):
        if fields["user_id"] is not None:
            raise IntegrityError("insert", {}, Exception("fk"))
        written.append(fields)

    with patch.object(report, "_insert_question_trace", insert):
        await report._record_question_trace(
            _base_state(user_sub="nobody", thread_id="t1"),
            status="verified",
            fallback_level="none",
            uncovered_requests=[],
        )

    assert len(written) == 1
    assert written[0]["user_id"] is None
    assert written[0]["trace_id"] == "trace-1"


def test_a_turn_whose_fetches_all_failed_reports_no_answer():
    """ADR 102: a failed tool produces no bundles, so the coverage scan
    saw nothing missing and called a turn that delivered nothing `none`."""
    state = _turn_with_calls({"error": "api_timeout", "message": "unreachable"})
    state["final_answer"] = "Não foi possível obter os dados."

    assert report._fallback_level_for(state, []) == "no_answer"


def test_a_turn_where_only_some_fetches_failed_reports_partial():
    state = _turn_with_calls(
        {"error": "api_timeout"},
        {"bundles": [{"values": {"2022": 14.9}}]},
    )
    state["final_answer"] = "Metade dos dados."

    assert report._fallback_level_for(state, []) == "partial"


def test_an_agent_protocol_error_is_not_an_infrastructure_failure():
    """The guardrails correcting a malformed call inside the loop must not
    downgrade an answer that came out right."""
    state = _turn_with_calls(
        {"error": "unresolved_indicator_code"},
        {"bundles": [{"values": {"2022": 14.9}}]},
    )
    state["final_answer"] = "Resposta completa."

    assert report._fallback_level_for(state, []) == "none"


@pytest.mark.asyncio
async def test_the_audit_row_carries_the_two_rates_h1a_compares():
    """ADR 107: os dois braços de H1a são verificação ligada contra
    desligada, e falham de maneiras diferentes — ligada transforma uma
    citação má em lacuna visível, desligada deixa passar o número do
    modelo. Uma taxa só não reporta as duas, por isso o audit_log (180
    dias) leva `verification_enabled` e `gap_count` lado a lado."""
    session = MagicMock()
    state = _base_state(final_answer="O valor foi {v1}.", cited_values=[])

    with _patched_session_factory(session):
        await report.run(state)

    completed = [row for row in _audit_rows(session) if row.event_type == "report_completed"]
    details = completed[0].details

    assert details["verification_enabled"] is True
    assert details["gap_count"] == 1
    assert details["reference_unresolved_count"] == 0


def _turno_com_analises(*erros: str | None, pergunta: str = "quanto variou em percentagem?"):
    """Um turno com N chamadas a run_analysis, cada uma com o erro dado
    (ou None para sucesso)."""
    from src.models.contracts import QuestionIntent

    rewritten = MagicMock()
    rewritten.intents = [
        QuestionIntent(text=pergunta, in_scope=True, indicator="poluicao do ar", countries=["BRA"])
    ]
    return _base_state(
        rewritten=rewritten,
        messages=[
            {
                "role": "assistant",
                "tool_calls": [
                    {"id": f"a{i}", "function": {"name": "run_analysis"}}
                    for i, _ in enumerate(erros)
                ],
            }
        ],
        tool_call_results={
            f"a{i}": ({"error": erro} if erro else {"output": 12.1, "code": "x"})
            for i, erro in enumerate(erros)
        },
    )


def test_an_answer_whose_calculation_never_ran_is_not_verified():
    """ADR 112: sete análises falharam seguidas e a resposta saiu como
    `verified`, citando os valores brutos sem nunca calcular o que foi
    perguntado. A cobertura não a apanhava: os INPUTS tinham chegado."""
    state = _turno_com_analises("llm_timeout", "llm_timeout", "llm_timeout")

    assert report._failed_derivations(state) == ["quanto variou em percentagem?"]
    assert report._status_for(state, [], []) == "delivered_with_caveats"


def test_one_successful_analysis_among_failures_is_not_a_failed_derivation():
    """O valor existe — as tentativas falhadas antes dele são custo, não
    ausência."""
    state = _turno_com_analises("llm_timeout", "llm_timeout", None)

    assert report._failed_derivations(state) == []


def test_a_turn_with_no_calculation_at_all_is_untouched():
    """Uma pergunta de consulta não tem derivação para falhar."""
    state = _com_valor_verificado(messages=[], tool_call_results={})

    assert report._failed_derivations(state) == []
    assert report._status_for(state, [], []) == "verified"


def test_an_answer_that_cites_nothing_is_not_called_verified():
    """ "Verified" afirma uma garantia sobre números. Sem um único valor
    citado é verdade vazia — um "todos" sobre conjunto vazio — e mentira
    prática: observado em uso real, uma recusa de pedido fora de âmbito
    saiu com "todos os valores vieram do Banco Mundial" (ADR 142)."""
    state = _base_state(cited_values=[], verification=_empty_verification(checked_count=0))

    assert report._status_for(state, [], []) == "answered_without_values"


def test_a_rag_answer_the_judge_confirmed_is_verified_without_numbers():
    """ADR 432: o juiz conferiu o texto frase a frase; sair "sem números" dizia ao
    leitor que nada tinha sido confirmado."""
    from src.models.contracts import GroundingReport

    state = _base_state(
        cited_values=[],
        verification=_empty_verification(checked_count=0),
        sentence_check={"ran": True},
        grounding=GroundingReport(enabled=True, reason="judged"),
    )
    assert report._status_for(state, [], []) == "verified"
    # Sem o juiz, continua sem nada a conferir.
    sem_juiz = {**state, "sentence_check": None}
    assert report._status_for(sem_juiz, [], []) == "answered_without_values"


def test_the_verifier_being_off_stays_distinct_from_having_nothing_to_verify():
    """São ausências diferentes: uma é a condição (2) da escada da §7.4, a
    outra é uma resposta sem números. Colapsá-las faria a H1c comparar
    coisas que não são comparáveis."""
    desligado = _base_state(verification=_empty_verification(enabled=False))
    sem_valores = _base_state(verification=_empty_verification(enabled=True, checked_count=0))

    assert report._status_for(desligado, [], []) == "completed"
    assert report._status_for(sem_valores, [], []) == "answered_without_values"


def test_the_user_is_told_which_request_went_uncomputed():
    state = _turno_com_analises("llm_timeout")

    nota = report._uncovered_note(state)

    assert nota is not None
    assert "quanto variou em percentagem?" in nota


def _integrity_error(sqlstate: str | None):
    """Um IntegrityError com o código do driver, como o psycopg o entrega."""
    from sqlalchemy.exc import IntegrityError

    orig = Exception("boom")
    orig.sqlstate = sqlstate
    return IntegrityError("insert", {}, orig)


@pytest.mark.asyncio
async def test_a_duplicate_trace_id_is_not_retried():
    """ADR 114: trace_id é a chave primária. Repetir o insert falharia de
    forma idêntica — a recuperação antiga tentava na mesma, registava um
    traceback inteiro e perdia a linha em silêncio."""
    tentativas = []

    async def insert(fields):
        tentativas.append(fields)
        raise _integrity_error("23505")

    with patch.object(report, "_insert_question_trace", insert):
        await report._record_question_trace(
            _base_state(user_sub="u1", thread_id="t1"),
            status="verified",
            fallback_level="none",
            uncovered_requests=[],
        )

    assert len(tentativas) == 1


@pytest.mark.asyncio
async def test_an_unclassifiable_error_keeps_the_old_recovery():
    """Sem código do driver não se classifica — e a recuperação conhecida
    (tentar sem user_id) vale mais do que desistir."""
    tentativas = []

    async def insert(fields):
        tentativas.append(fields)
        if len(tentativas) == 1:
            raise _integrity_error(None)

    with patch.object(report, "_insert_question_trace", insert):
        await report._record_question_trace(
            _base_state(user_sub="desconhecido", thread_id="t1"),
            status="verified",
            fallback_level="none",
            uncovered_requests=[],
        )

    assert len(tentativas) == 2
    assert tentativas[1]["user_id"] is None


@pytest.mark.asyncio
async def test_an_explained_indicator_counts_as_a_served_request():
    """Uma pergunta explicativa ("qual a diferença entre estes indicadores")
    é servida pelo explain_indicator e nunca faz um fetch. Contar só os
    fetches marcava a resposta como por responder DEPOIS de a responder bem
    — observado em uso real (ADR 138)."""
    session = MagicMock()
    state = _base_state(
        final_answer="NY.ADJ.DFOR.GN.ZS mede a depleção líquida de florestas…",
        rewritten=_intents(("qual a diferença entre estes indicadores", True, "florestas")),
        tool_call_results={
            "call_1": {"mentions": [{"request": 1, "candidates": [{"code": "NY.ADJ.DFOR.GN.ZS"}]}]}
        },
        messages=[
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "call_2",
                        "function": {
                            "name": "explain_indicator",
                            "arguments": '{"indicator_code": "NY.ADJ.DFOR.GN.ZS"}',
                        },
                    }
                ],
            }
        ],
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] != "delivered_with_caveats"
    assert "was not answered" not in result["final_answer"]


@pytest.mark.asyncio
async def test_a_coverage_comparison_counts_as_a_served_request():
    """Mesmo modo de falha da ADR 138, repetido: criei a ferramenta e não
    atualizei quem decide o que é "servido", pelo que a resposta certa saía
    marcada como por responder (ADR 143)."""
    session = MagicMock()
    state = _base_state(
        final_answer="O indicador com dados mais recentes é AG.LND.FRLS.HA.",
        rewritten=_intents(("qual destes tem dados mais recentes", True, "desflorestação")),
        tool_call_results={
            "call_1": {"mentions": [{"request": 1, "candidates": [{"code": "AG.LND.FRLS.HA"}]}]}
        },
        messages=[
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "call_2",
                        "function": {
                            "name": "compare_indicator_coverage",
                            # PLURAL, como a ferramenta realmente recebe: a
                            # primeira versão deste teste usava o singular e
                            # passava contra uma correção que não funcionava.
                            "arguments": '{"indicator_codes": ["AG.LND.FRLS.HA"]}',
                        },
                    }
                ],
            }
        ],
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] != "delivered_with_caveats"


@pytest.mark.asyncio
async def test_the_word_none_is_an_empty_list_said_out_loud():
    """Observado em uso real (ADR 150): a resposta trazia "O seguinte veio do
    conhecimento próprio do modelo: - None", e o estado descia a
    delivered_with_caveats — dois parágrafos de aviso para dizer que
    não havia nada a avisar."""
    session = MagicMock()
    state = _com_valor_verificado(unsupported_parts=["None"])

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] == "verified"
    assert "None" not in result["final_answer"]


def test_placeholder_words_are_not_claims():
    for palavra in ("None", "none", "N/A", "nenhum", "Nada.", "-", ""):
        assert not report._is_a_claim(palavra), palavra


def test_a_real_claim_survives_the_filter():
    """O filtro não pode engolir o que o campo existe para apanhar."""
    assert report._is_a_claim("As emissões caíram por causa da taxa de carbono.")


# --- Knowledge Mode (§5.2, Fase 4.4) ------------------------------------


def _searched_the_corpus(*, excerpt_count: int = 0, error: str | None = None) -> dict:
    """As duas metades de uma chamada real: o tool_call na mensagem do
    assistente e o resultado guardado. `_corpus_outcome` lê as duas, como o
    `_fetch_outcome` — um regime derivado de chamadas reais, não de um campo
    que alguém escreve pelo caminho."""
    content: dict = {"error": error} if error else {"excerpt_count": excerpt_count, "excerpts": []}
    return {
        "messages": [
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "call_s1",
                        "type": "function",
                        "function": {"name": "search_esg_documents", "arguments": "{}"},
                    }
                ],
            }
        ],
        "tool_call_results": {"call_s1": content},
    }


@pytest.mark.asyncio
async def test_knowledge_mode_when_the_corpus_was_searched_and_had_nothing():
    """O terceiro regime da §5.2: procurou-se, não havia fontes, e escalar
    para um humano que também não as tem seria inútil. O flag é obrigatório
    e a garantia sobre os números mantém-se."""
    session = MagicMock()
    state = _com_valor_verificado(
        final_answer="As emissões caíram por causa do mix energético.",
        unsupported_parts=["a explicação causal da queda"],
        **_searched_the_corpus(excerpt_count=0),
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] == "answered_from_model_knowledge"
    # O flag vive no RODAPÉ do cliente, que este estado carrega
    # (`status_answered_from_model_knowledge`): repeti-lo no corpo da resposta
    # dava dois parágrafos seguidos com o mesmo ℹ️, observado em uso real.
    assert catalog.get("note_knowledge_mode", None) not in result["final_answer"]
    # E não cai na lista de partes: duas notas a dizer o mesmo foi o defeito
    # reportado em uso real da primeira vez.
    assert catalog.get("note_unsupported", None) not in result["final_answer"]


@pytest.mark.asyncio
async def test_unsourced_prose_without_a_search_is_not_knowledge_mode():
    """ "Não existem chunks relevantes" não é "ninguém procurou". Dizer ao
    utilizador que não há documentação sem ter procurado seria falso, e
    inflacionaria a taxa de ativação da §7.2 com turnos em que o agente
    decidiu não recuperar — que é o que a H2 quer ver em separado."""
    session = MagicMock()
    state = _com_valor_verificado(
        final_answer="As emissões caíram por causa do mix energético.",
        unsupported_parts=["a explicação causal da queda"],
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] == "delivered_with_caveats"
    assert catalog.get("note_knowledge_mode", None) not in result["final_answer"]
    assert catalog.get("note_unsupported", None) in result["final_answer"]


@pytest.mark.asyncio
async def test_an_unreachable_index_is_not_absence_of_coverage():
    """Prometer que não há documentação quando não se conseguiu ler o índice
    inventaria um facto sobre o corpus."""
    session = MagicMock()
    state = _com_valor_verificado(
        final_answer="As emissões caíram por causa do mix energético.",
        unsupported_parts=["a explicação causal da queda"],
        **_searched_the_corpus(error="corpus_unavailable"),
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] == "delivered_with_caveats"
    assert report._corpus_outcome(state) == "unavailable"


@pytest.mark.asyncio
async def test_a_lookup_with_no_corpus_coverage_is_not_knowledge_mode():
    """Sem prosa própria não há nada para sinalizar: um lookup numérico cujo
    corpus não tinha nada continua a ser só um lookup verificado."""
    session = MagicMock()
    state = _com_valor_verificado(
        final_answer="A área florestal foi 36.2%.", **_searched_the_corpus(excerpt_count=0)
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] == "verified"


@pytest.mark.asyncio
async def test_excerpts_found_means_the_prose_is_unsourced_not_uncovered():
    """O corpus respondeu e a prosa mesmo assim não cita nada: é o caso de
    fundamentação baixa (4.5), não o Knowledge Mode."""
    session = MagicMock()
    state = _com_valor_verificado(
        final_answer="As emissões caíram por causa do mix energético.",
        unsupported_parts=["a explicação causal da queda"],
        **_searched_the_corpus(excerpt_count=3),
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] == "delivered_with_caveats"
    assert report._corpus_outcome(state) == "covered"


@pytest.mark.asyncio
async def test_knowledge_mode_is_queued_for_offline_annotation():
    """A §7.2 mede a taxa de ativação E a correção do flag — a segunda é
    revisão manual, e por isso precisa da pergunta e da prosa guardadas para
    além dos 90 dias do question_trace."""
    from src.models.db import AnalysisQueueEntry

    session = MagicMock()
    state = _com_valor_verificado(
        final_answer="As emissões caíram por causa do mix energético.",
        unsupported_parts=["a explicação causal da queda"],
        **_searched_the_corpus(excerpt_count=0),
    )

    with _patched_session_factory(session):
        await report.run(state)

    fila = [c[0][0] for c in session.add.call_args_list if isinstance(c[0][0], AnalysisQueueEntry)]
    assert len(fila) == 1
    assert fila[0].reason == "knowledge_mode"
    assert fila[0].payload["corpus_outcome"] == "no_coverage"
    assert fila[0].payload["unsupported_parts"] == ["a explicação causal da queda"]


@pytest.mark.asyncio
async def test_a_failed_queue_write_never_costs_the_user_the_answer():
    """Mesma disciplina das escritas de auditoria: perder uma linha de fila é
    perder uma amostra, não a resposta."""
    session = MagicMock()
    state = _com_valor_verificado(
        final_answer="As emissões caíram por causa do mix energético.",
        unsupported_parts=["a explicação causal da queda"],
        **_searched_the_corpus(excerpt_count=0),
    )

    with (
        _patched_session_factory(session),
        patch.object(report, "AnalysisQueueEntry", side_effect=RuntimeError("no table")),
    ):
        result = await report.run(state)

    assert result["status"] == "answered_from_model_knowledge"
    assert result["final_answer"]


@pytest.mark.asyncio
async def test_the_corpus_outcome_reaches_the_audit_log():
    session = MagicMock()
    state = _com_valor_verificado(
        final_answer="As emissões caíram por causa do mix energético.",
        unsupported_parts=["a explicação causal da queda"],
        **_searched_the_corpus(excerpt_count=0),
    )

    with _patched_session_factory(session):
        await report.run(state)

    concluido = next(r for r in _audit_rows(session) if r.event_type == "report_completed")
    assert concluido.details["corpus_outcome"] == "no_coverage"
    assert concluido.details["knowledge_mode"] is True


# --- fundamentação baixa (§6.8, Fase 4.5) -------------------------------


def _grounding(score: float, *, unsupported: int = 1, **overrides) -> GroundingReport:
    fields = {
        "enabled": True,
        "score": score,
        "unsupported": [f"frase {i}" for i in range(unsupported)],
    }
    fields.update(overrides)
    return GroundingReport(**fields)


@pytest.mark.asyncio
async def test_low_grounding_is_delivered_with_a_warning_never_blocked():
    """§6.8: entrega com aviso e fila de análise posterior, sem bloqueio — a
    resposta já está escrita e quem perguntou decide o que faz com ela."""
    session = MagicMock()
    state = _com_valor_verificado(
        final_answer="A queda deveu-se ao mix energético.",
        grounding=_grounding(0.41, unsupported=2),
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] == "delivered_with_caveats"
    assert catalog.get("caveat_low_grounding", None, n="2") in result["final_answer"]
    assert "A queda deveu-se ao mix energético." in result["final_answer"]


@pytest.mark.asyncio
async def test_grounding_above_the_threshold_changes_nothing():
    session = MagicMock()
    state = _com_valor_verificado(
        final_answer="A queda deveu-se ao mix energético.", grounding=_grounding(0.88)
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] == "verified"
    assert catalog.get("caveat_low_grounding", None, n="1") not in result["final_answer"]


@pytest.mark.asyncio
async def test_a_skipped_grounding_report_is_not_a_low_score():
    """Sem corpus (Knowledge Mode) ou sem prosa qualitativa (um lookup) não há
    pontuação — e ausência de medição não é uma medição má."""
    session = MagicMock()
    state = _com_valor_verificado(
        grounding=_grounding(None, skipped=True, reason="no_corpus_coverage", unsupported=0)
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] == "verified"


@pytest.mark.asyncio
async def test_low_grounding_is_queued_as_low_confidence_grounding():
    from src.models.db import AnalysisQueueEntry

    session = MagicMock()
    state = _com_valor_verificado(
        final_answer="A queda deveu-se ao mix energético.", grounding=_grounding(0.4)
    )

    with _patched_session_factory(session):
        await report.run(state)

    fila = [c[0][0] for c in session.add.call_args_list if isinstance(c[0][0], AnalysisQueueEntry)]
    assert [f.reason for f in fila] == ["low_confidence_grounding"]
    assert fila[0].payload["grounding"]["score"] == 0.4


@pytest.mark.asyncio
async def test_knowledge_mode_is_queued_once_not_twice():
    """Os dois motivos são exclusivos: sem corpus o grounding é `skipped`, por
    isso nunca há pontuação baixa a acrescentar uma segunda linha."""
    from src.models.db import AnalysisQueueEntry

    session = MagicMock()
    state = _com_valor_verificado(
        final_answer="As emissões caíram por causa do mix energético.",
        unsupported_parts=["a explicação causal da queda"],
        grounding=_grounding(None, skipped=True, reason="no_corpus_coverage", unsupported=0),
        **_searched_the_corpus(excerpt_count=0),
    )

    with _patched_session_factory(session):
        await report.run(state)

    fila = [c[0][0] for c in session.add.call_args_list if isinstance(c[0][0], AnalysisQueueEntry)]
    assert [f.reason for f in fila] == ["knowledge_mode"]


@pytest.mark.asyncio
async def test_the_grounding_report_reaches_the_trace_and_the_audit_log():
    """A groundedness da §7.2 reporta-se por condição da H3, e uma média não se
    recompõe a partir de um booleano — por isso vai o relatório inteiro."""
    session = MagicMock()
    state = _com_valor_verificado(
        final_answer="A queda deveu-se ao mix energético.", grounding=_grounding(0.62)
    )

    with _patched_session_factory(session):
        await report.run(state)

    from src.models.db import QuestionTrace

    traces = [c[0][0] for c in session.add.call_args_list if isinstance(c[0][0], QuestionTrace)]
    assert traces[0].grounding["score"] == 0.62
    concluido = next(r for r in _audit_rows(session) if r.event_type == "report_completed")
    assert concluido.details["grounding"]["score"] == 0.62


@pytest.mark.asyncio
async def test_both_warnings_fit_in_one_caveat_block():
    """Um marcador por preencher e prosa sem suporte são avisos diferentes; o
    cabeçalho é um só, para a resposta não levar dois blocos de aviso."""
    session = MagicMock()
    state = _com_valor_verificado(
        # Com um valor verificado na MESMA frase: uma frase só de buracos sai
        # inteira (ADR 321), e o que se mede aqui é o cabeçalho partilhado.
        final_answer="A cobertura é {v1}, a meta {v9}, e a queda deveu-se ao mix energético.",
        grounding=_grounding(0.3),
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["final_answer"].count(catalog.get("caveat_header", None)) == 1
    assert catalog.get("caveat_unresolved", None, n="1") in result["final_answer"]
    assert catalog.get("caveat_low_grounding", None, n="1") in result["final_answer"]


# --- o caminho e o regime (§7.2, Fase 4.6) ------------------------------


def _called(*names: str) -> dict:
    """Uma mensagem de assistente por chamada, na ordem em que aconteceram."""
    return {
        "messages": [
            {
                "role": "assistant",
                "tool_calls": [{"id": f"call_{i}", "type": "function", "function": {"name": name}}],
            }
            for i, name in enumerate(names)
        ]
    }


def _trace(session):
    from src.models.db import QuestionTrace

    return [c[0][0] for c in session.add.call_args_list if isinstance(c[0][0], QuestionTrace)][0]


@pytest.mark.asyncio
async def test_the_tools_the_agent_chose_are_recorded_in_order_with_repeats():
    """Duas chamadas ao mesmo fetch são um comportamento diferente de uma, e
    a ordem é o que permite ler a cadeia de decisão."""
    session = MagicMock()
    state = _com_valor_verificado(
        **_called("resolve_indicators_in_question", "fetch_indicator_data", "fetch_indicator_data")
    )

    with _patched_session_factory(session):
        await report.run(state)

    assert _trace(session).tools_invoked == [
        "resolve_indicators_in_question",
        "fetch_indicator_data",
        "fetch_indicator_data",
    ]


@pytest.mark.asyncio
async def test_a_numeric_answer_is_the_numeric_regime():
    session = MagicMock()
    state = _com_valor_verificado(**_called("fetch_indicator_data"))

    with _patched_session_factory(session):
        await report.run(state)

    assert _trace(session).answer_regime == "numeric"


@pytest.mark.asyncio
async def test_a_scored_answer_is_the_grounded_regime_even_with_numbers_in_it():
    """O regime nomeia o canal QUALITATIVO quando há um, e não o mais forte:
    os números são sempre verificados, por isso chamar "numeric" a uma resposta
    com duas páginas de explicação esconderia a parte de garantia mais fraca."""
    session = MagicMock()
    state = _com_valor_verificado(
        final_answer="A área era {v1}%. A queda seguiu-se à reforma.",
        grounding=_grounding(0.91),
        **_called("fetch_indicator_data", "search_esg_documents"),
    )

    with _patched_session_factory(session):
        await report.run(state)

    assert _trace(session).answer_regime == "grounded"


@pytest.mark.asyncio
async def test_knowledge_mode_wins_the_regime():
    session = MagicMock()
    state = _com_valor_verificado(
        final_answer="As emissões caíram por causa do mix energético.",
        unsupported_parts=["a explicação causal da queda"],
        grounding=_grounding(None, skipped=True, reason="no_corpus_coverage", unsupported=0),
        **_searched_the_corpus(excerpt_count=0),
    )

    with _patched_session_factory(session):
        await report.run(state)

    assert _trace(session).answer_regime == "knowledge_mode"


@pytest.mark.asyncio
async def test_an_answer_with_neither_numbers_nor_scorable_prose_has_no_regime():
    """Uma recusa fora de âmbito não é um regime de resposta e não deve entrar
    nas médias de nenhum dos três."""
    session = MagicMock()
    state = _base_state(final_answer="Isso está fora do que este sistema cobre.")

    with _patched_session_factory(session):
        await report.run(state)

    assert _trace(session).answer_regime == "none"


@pytest.mark.asyncio
async def test_a_degraded_turn_has_no_regime_at_all():
    """None, não "none": sem resposta não houve regime, e confundir os dois
    poria turnos sem resposta a contar como respostas sem conteúdo citável."""
    session = MagicMock()

    with _patched_session_factory(session):
        await report.run(_base_state(final_answer=None, fallback_level="no_answer"))

    assert _trace(session).answer_regime is None


@pytest.mark.asyncio
async def test_the_path_also_reaches_the_audit_log_which_outlives_the_trace():
    """ "O agente escolheu recuperar?" é uma tendência, e uma tendência precisa
    da tabela de 180 dias, não da de 90 (mesmo argumento da ADR 91)."""
    session = MagicMock()
    state = _com_valor_verificado(**_called("search_esg_documents"))

    with _patched_session_factory(session):
        await report.run(state)

    concluido = next(r for r in _audit_rows(session) if r.event_type == "report_completed")
    assert concluido.details["tools_invoked"] == ["search_esg_documents"]
    assert concluido.details["answer_regime"] == "numeric"


# --- desvio material (ADR 169) -------------------------------------------


def _com_desvio(*, rounding: bool, n: int = 1, **overrides) -> dict:
    """Estado com desvio(s) entre o valor declarado e o endereçado."""
    verification = _empty_verification(
        checked_count=1,
        verified_count=1,
        reference_resolved_count=1,
        reference_mismatch_count=n,
        reference_mismatches=[
            {
                "placeholder": f"v{i}",
                "claimed": 57136 if not rounding else 36.2,
                "addressed": 36.155,
                "relative_difference": 1580.0 if not rounding else 0.001,
                "rounding": rounding,
            }
            for i in range(1, n + 1)
        ],
    )
    return _com_valor_verificado(verification=verification, **overrides)


@pytest.mark.asyncio
async def test_a_material_mismatch_is_served_without_a_note():
    """ADR 394: o verificador serve o valor da morada e o desvio fica para a
    análise posterior (fila + auditoria). O leitor não recebe uma nota sobre
    um número que já é o da fonte."""
    session = MagicMock()
    state = _com_desvio(rounding=False, final_answer="O ano mais recente sendo 36.155.")

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] == "verified"
    assert catalog.get("caveat_header", None) not in result["final_answer"]


@pytest.mark.asyncio
async def test_a_rounding_mismatch_changes_nothing():
    """Se o modelo escreveu 36.2 e o servidor inseriu 36.155, a frase aguenta:
    avisar aqui gastaria a atenção do leitor no caso benigno."""
    session = MagicMock()
    state = _com_desvio(rounding=True, final_answer="A área florestal foi 36.155%.")

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] == "verified"
    assert catalog.get("caveat_header", None) not in result["final_answer"]


@pytest.mark.asyncio
async def test_a_material_mismatch_is_queued_with_its_magnitude():
    from src.models.db import AnalysisQueueEntry

    session = MagicMock()
    state = _com_desvio(rounding=False, final_answer="O ano mais recente sendo 36.155.")

    with _patched_session_factory(session):
        await report.run(state)

    fila = [c[0][0] for c in session.add.call_args_list if isinstance(c[0][0], AnalysisQueueEntry)]
    assert [f.reason for f in fila] == ["reference_mismatch"]


@pytest.mark.asyncio
async def test_the_magnitudes_reach_the_audit_log():
    """Sete desvios em 820 turnos: sem a magnitude guardada, nenhum limiar pode
    ser escolhido a partir de dados reais."""
    session = MagicMock()
    state = _com_desvio(rounding=False, final_answer="O ano mais recente sendo 36.155.")

    with _patched_session_factory(session):
        await report.run(state)

    concluido = next(r for r in _audit_rows(session) if r.event_type == "report_completed")
    assert concluido.details["material_mismatch_count"] == 1
    assert concluido.details["reference_mismatches"][0]["claimed"] == 57136


@pytest.mark.asyncio
async def test_an_unresolved_placeholder_is_noted_beside_a_mismatch():
    """Um marcador por preencher é o que o leitor precisa de saber; o desvio
    material ao lado não acrescenta nota (ADR 394)."""
    session = MagicMock()
    state = _com_desvio(rounding=False, final_answer="A cobertura é {v9} e o valor foi {v1}.")

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["final_answer"].count(catalog.get("caveat_header", None)) == 1
    assert catalog.get("caveat_unresolved", None, n="1") in result["final_answer"]


# --- unservable_requests derivado do servidor (ADR 175) ------------------


def _com_intents(*intents, **overrides) -> dict:
    from src.models.contracts import QuestionIntent, RewrittenQuestion

    return _com_valor_verificado(
        rewritten=RewrittenQuestion(
            standalone_question="…",
            used_history=False,
            confidence=1.0,
            intents=[QuestionIntent(**i) for i in intents],
        ),
        **overrides,
    )


def _trace_de(session):
    from src.models.db import QuestionTrace

    return [c[0][0] for c in session.add.call_args_list if isinstance(c[0][0], QuestionTrace)][0]


@pytest.mark.asyncio
async def test_an_out_of_scope_refusal_is_not_an_unservable_request():
    """Dois eixos diferentes: o tempo em Lisboa não é um pedido ESG sem
    ferramenta, é um pedido que não é ESG. Contá-lo aqui inflaciona a métrica
    que decide o que construir."""
    session = MagicMock()
    state = _com_intents(
        {"text": "o tempo amanhã para Lisboa", "in_scope": False},
        out_of_scope=["o tempo amanhã para Lisboa"],
        unservable_requests=["o tempo amanhã para Lisboa"],
    )

    with _patched_session_factory(session):
        await report.run(state)

    assert _trace_de(session).unservable_requests == []


@pytest.mark.asyncio
async def test_a_request_the_turn_served_is_not_unservable():
    """O modelo declarou como impossível algo que ele próprio respondeu."""
    session = MagicMock()
    # Um turno REALMENTE servido: a resolução ligou o pedido 1 ao código, e uma
    # chamada de fetch usou esse código. Sem as duas metades o servidor não
    # consegue provar que serviu, e aí aceitar a declaração do modelo é o
    # comportamento certo — foi o que a primeira versão deste teste ignorou.
    state = _com_intents(
        {
            "text": "área florestal do Brasil",
            "in_scope": True,
            "indicator": "área florestal",
            "countries": ["brasil"],
        },
        unservable_requests=["área florestal do Brasil"],
        messages=[
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "fetch_indicator_data",
                            "arguments": json.dumps({"indicator_code": "AG.LND.FRST.ZS"}),
                        },
                    }
                ],
            }
        ],
        tool_call_results={
            "call_0": {
                "mentions": [
                    {
                        "phrase": "área florestal",
                        "request": 1,
                        "candidates": [{"code": "AG.LND.FRST.ZS", "name": "Forest area"}],
                    }
                ]
            },
            "call_1": {
                "bundles": [
                    {
                        "indicator_code": "AG.LND.FRST.ZS",
                        "country_code": "BRA",
                        "values": {"2023": 58.98},
                    }
                ]
            },
        },
    )

    with _patched_session_factory(session):
        await report.run(state)

    assert _trace_de(session).unservable_requests == []


@pytest.mark.asyncio
async def test_a_chart_request_is_derived_even_when_the_model_stays_silent():
    """Sem isto escapa aos DOIS sinais: o modelo pode não a declarar, e não
    aparece nos pedidos por cobrir, porque esses exigem que a intenção nomeie
    um indicador — "faz-me um gráfico disso" não nomeia nenhum."""
    session = MagicMock()
    state = _com_intents(
        {"text": "faz-me um gráfico disso", "in_scope": True},
        unservable_requests=[],
    )

    with _patched_session_factory(session):
        await report.run(state)

    assert _trace_de(session).unservable_requests == ["faz-me um gráfico disso"]


@pytest.mark.asyncio
async def test_an_email_request_is_derived_even_when_the_model_stays_silent():
    """HU2-02 (ADR 369): o sistema não envia nada para fora da conversa."""
    session = MagicMock()
    pedido = "Envia-me por email a série completa do PIB de Portugal."
    state = _com_intents({"text": pedido, "in_scope": True}, unservable_requests=[])

    with _patched_session_factory(session):
        await report.run(state)

    assert _trace_de(session).unservable_requests == [pedido]


@pytest.mark.asyncio
async def test_a_placeholder_word_is_not_a_request():
    session = MagicMock()
    state = _com_intents(
        {"text": "área florestal do Brasil", "in_scope": True},
        unservable_requests=["None"],
    )

    with _patched_session_factory(session):
        await report.run(state)

    assert _trace_de(session).unservable_requests == []


@pytest.mark.asyncio
async def test_a_genuine_declaration_survives_and_is_not_duplicated():
    """Uma exportação para CSV é reconhecida pelos dois caminhos; a união não
    pode contá-la duas vezes."""
    session = MagicMock()
    state = _com_intents(
        {"text": "exporta isto para csv", "in_scope": True},
        unservable_requests=["exporta isto para csv"],
    )

    with _patched_session_factory(session):
        await report.run(state)

    assert _trace_de(session).unservable_requests == ["exporta isto para csv"]


@pytest.mark.asyncio
async def test_the_audit_separates_declared_from_derived():
    """A §7.2 precisa de saber se a demanda veio do modelo a reconhecê-la ou do
    servidor a reconhecê-la por ele."""
    session = MagicMock()
    state = _com_intents(
        {"text": "faz-me um gráfico disso", "in_scope": True}, unservable_requests=[]
    )

    with _patched_session_factory(session):
        await report.run(state)

    concluido = next(r for r in _audit_rows(session) if r.event_type == "report_completed")
    assert concluido.details["unservable_request_count"] == 1
    assert concluido.details["unservable_declared_count"] == 0


@pytest.mark.parametrize(
    ("citados", "esperado"),
    [
        ([{"placeholder": "v1", "value": 58.9, "verified": True}], "numeric"),
        ([{"placeholder": "v1", "value": "hectares", "verified": True}], "none"),
        (
            [
                {"placeholder": "v1", "value": "hectares", "verified": True},
                {"placeholder": "v2", "value": "Annual", "verified": True},
            ],
            "none",
        ),
        # Uma mistura é numérica: há um número na resposta.
        (
            [
                {"placeholder": "v1", "value": "hectares", "verified": True},
                {"placeholder": "v2", "value": 3290645.0, "verified": True},
            ],
            "numeric",
        ),
        # Um número que não resolveu não faz da resposta uma resposta numérica.
        ([{"placeholder": "v1", "value": 58.9, "unresolved": True}], "none"),
        # Um ANO é o rótulo de um ponto de dados, não uma quantidade: uma
        # resposta de metadados que cita o ano mais recente não é numérica.
        ([{"placeholder": "v1", "value": 2021, "field": "year", "verified": True}], "none"),
        (
            [
                {"placeholder": "v1", "value": 1990, "field": "first_year", "verified": True},
                {"placeholder": "v2", "value": 2023, "field": "last_year", "verified": True},
            ],
            "none",
        ),
    ],
)
def test_the_regime_is_numeric_only_when_a_number_was_actually_cited(citados, esperado):
    """Apanhado pelo arnês na primeira corrida (ADR 182): quatro perguntas de
    metadados, sem um único número, saíam `numeric` porque `checked_count` conta
    também os atributos de TEXTO (ADR 149, 179, 180). É este campo que a §7.2 usa
    para partir as médias."""
    state = {
        "cited_values": citados,
        "verification": _empty_verification(checked_count=len(citados), verified_count=1),
        "grounding": None,
    }

    assert report._answer_regime(state, knowledge_mode=False) == esperado


def test_a_future_year_is_an_unservable_request_when_the_corpus_was_not_used():
    """Apanhado pelo arnês (ADR 182): "qual vai ser a taxa de desemprego da
    Polónia em 2030?" saiu `verified`, com um número histórico debaixo de uma
    pergunta sobre o futuro. O ANO é o sinal — palavras de futuro seriam 47
    línguas de lógica, e a lógica fica em poucas (ADR 172/174)."""
    futuro = datetime.now(UTC).year + 4
    intent = QuestionIntent(
        text=f"Qual vai ser a taxa de desemprego da Polónia em {futuro}?",
        in_scope=True,
        indicator="taxa de desemprego",
        countries=["Polónia"],
    )
    state = {
        "rewritten": SimpleNamespace(intents=[intent]),
        "unservable_requests": [],
        "out_of_scope": [],
        "retrieved_chunks": [],
        "tool_call_results": {},
        "messages": [],
    }

    assert report._unservable_requests(state) == [intent.text]


def test_a_future_year_answered_from_the_corpus_is_servable():
    """Os relatórios projetam até 2050: perguntar o que o relatório projeta é
    servível, e marcá-lo como impossível seria acusar o RAG de não existir."""
    intent = QuestionIntent(
        text="O que projeta o relatório para 2050?",
        in_scope=True,
        indicator=None,
        countries=["Polónia"],
    )
    state = {
        "rewritten": SimpleNamespace(intents=[intent]),
        "unservable_requests": [],
        "out_of_scope": [],
        "retrieved_chunks": [{"chunk_id": "a", "text": "…", "metadata": {}}],
        "tool_call_results": {},
        "messages": [],
    }

    assert report._unservable_requests(state) == []


def test_the_current_year_is_not_a_forecast():
    """O ano em curso tem dados parciais e é uma pergunta legítima."""
    intent = QuestionIntent(
        text=f"Emissões da Polónia em {datetime.now(UTC).year}",
        in_scope=True,
        indicator="emissões",
        countries=["Polónia"],
    )
    state = {
        "rewritten": SimpleNamespace(intents=[intent]),
        "unservable_requests": [],
        "out_of_scope": [],
        "retrieved_chunks": [],
        "tool_call_results": {},
        "messages": [],
    }

    assert report._unservable_requests(state) == []


# --- quem calculou o número (ADR 187) ---


def test_a_sandbox_number_is_marked_as_the_sandbox_s():
    """A §7 conta os caminhos em separado: oferecer escalares derivados alivia o
    modelo mas chama o run_analysis menos vezes, e sem esta marca a taxa de uso
    do sandbox baixava sem deixar rasto de porquê."""
    state = _turn_with_calls({"output": 21.49, "error": None})
    chamada = next(iter(state["tool_call_results"]))
    state["messages"] = [
        {
            "role": "assistant",
            "tool_calls": [{"id": chamada, "function": {"name": "run_analysis"}}],
        }
    ]
    state["cited_values"] = [{"value": 21.49, "source_tool_call_id": chamada, "verified": True}]

    assert report._build_lineage(state)[0].computed_by == "sandbox"


def test_a_server_derived_scalar_is_marked_as_the_server_s():
    state = _turn_with_calls({"values": {"ZAF": 81.6, "POL": 60.1}, "coverage_ratio": 4.0})
    chamada = next(iter(state["tool_call_results"]))
    state["messages"] = [
        {
            "role": "assistant",
            "tool_calls": [
                {"id": chamada, "function": {"name": "fetch_indicator_across_countries"}}
            ],
        }
    ]
    state["cited_values"] = [
        {"value": 4.0, "field": "coverage_ratio", "source_tool_call_id": chamada, "verified": True}
    ]

    assert report._build_lineage(state)[0].computed_by == "server"


def test_a_plain_data_point_is_marked_as_read_from_the_source():
    state = _turn_with_calls({"values": {"ZAF": 81.6}})
    chamada = next(iter(state["tool_call_results"]))
    state["messages"] = [
        {
            "role": "assistant",
            "tool_calls": [
                {"id": chamada, "function": {"name": "fetch_indicator_across_countries"}}
            ],
        }
    ]
    state["cited_values"] = [{"value": 81.6, "source_tool_call_id": chamada, "verified": True}]

    assert report._build_lineage(state)[0].computed_by == "source"


# --- o par (resposta rejeitada, resultado final) da H2c (ADR 215) ---


def _com_recusas(recusas: list[dict], **overrides) -> dict:
    estado = _base_state(refusals=recusas, final_answer="A resposta final.")
    estado.update(overrides)
    return estado


def test_a_refusal_the_model_acted_on_is_marked_rewritten():
    """A resposta final difere da rejeitada: o modelo atendeu. Se ficou MELHOR é
    o avaliador que o diz, com a asserção do caso — não este campo."""
    estado = _com_recusas([{"reason": "answered_without_searching", "rejected_answer": "A velha."}])

    assert report.refusal_outcomes(estado, "verified") == [
        {
            "reason": "answered_without_searching",
            "at_iteration": None,
            "outcome": "rewritten",
            "final_status": "verified",
        }
    ]


def test_a_refusal_that_killed_the_turn_is_marked_as_costing_it():
    """Medido no F-01 (ADR 207): a recusa consumiu as iterações que faltavam e
    uma resposta honesta virou `degraded`. É o contra-exemplo que derruba o "a
    recusa só pode melhorar" que escrevi em três ADRs."""
    estado = _com_recusas(
        [{"reason": "answered_without_searching", "rejected_answer": "A velha."}],
        terminal_reason="cost_budget_exceeded",
    )

    assert report.refusal_outcomes(estado, "degraded")[0]["outcome"] == "cost_the_turn"


def test_a_refusal_the_model_ignored_is_marked_unchanged():
    """Voltou a submeter o mesmo texto: a recusa foi lida e não produziu efeito."""
    estado = _com_recusas(
        [{"reason": "placeholder_without_a_citation", "rejected_answer": "A resposta final."}]
    )

    assert report.refusal_outcomes(estado, "delivered_with_caveats")[0]["outcome"] == "unchanged"


def test_a_turn_with_no_refusal_records_nothing():
    """O denominador da H2c são os turnos em que houve recusa, e um turno limpo
    não entra nele."""
    assert report.refusal_outcomes(_base_state(), "verified") == []


def test_every_refusal_of_a_turn_is_recorded_not_just_the_last():
    """Um turno pode levar até quatro recusas, uma de cada tipo, e cada uma tem o
    seu resultado."""
    estado = _com_recusas(
        [
            {"reason": "answered_without_searching", "rejected_answer": "A."},
            {"reason": "placeholder_without_a_citation", "rejected_answer": "B."},
        ]
    )

    resultados = report.refusal_outcomes(estado, "verified")

    assert [r["reason"] for r in resultados] == [
        "answered_without_searching",
        "placeholder_without_a_citation",
    ]


@pytest.mark.asyncio
async def test_a_degraded_turn_still_records_its_refusals():
    """O caminho `degraded` tinha um retorno ANTECIPADO em `report.run`, pelo que
    o único resultado que a H2c precisava de contar — `cost_the_turn` — era o
    único que nunca era registado. Medido no F-01: duas corridas com
    `search_retry` disparado e zero recusas gravadas (ADR 215)."""
    estado = _base_state(
        final_answer=None,
        refusals=[{"reason": "answered_without_searching", "rejected_answer": "A velha."}],
        terminal_reason="cost_budget_exceeded",
        fallback_level="no_answer",
    )
    eventos: list[tuple] = []

    async def _apanhar(trace_id, event_type, details, **_):
        eventos.append((event_type, details))

    with (
        patch.object(report.audit, "record_event", _apanhar),
        patch.object(report, "_record_question_trace", AsyncMock()),
    ):
        await report.run(estado)

    recusas = [d for t, d in eventos if t == "refusal_outcomes"]
    assert recusas, "um turno degradado tem de registar as recusas que o antecederam"
    assert recusas[0]["refusals"][0]["outcome"] == "cost_the_turn"


@pytest.mark.asyncio
async def test_the_flag_survives_when_the_footer_says_something_else():
    """O estado mais grave ganha: fundamentação fraca empurra o rodapé para
    `delivered_with_caveats`, e aí o aviso obrigatório da §5.2 tem de vir no
    corpo da resposta — ou perde-se, que é o oposto de obrigatório."""
    session = MagicMock()
    state = _com_valor_verificado(
        final_answer="As emissões caíram por causa do mix energético.",
        unsupported_parts=["a explicação causal da queda"],
        **_searched_the_corpus(excerpt_count=0),
    )
    state["grounding"] = _grounding(0.41, unsupported=2)

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] != "answered_from_model_knowledge"
    assert catalog.get("note_knowledge_mode", None) in result["final_answer"]


# --- Quantas notas uma resposta pode acumular (ADR 225) ----------------------
def _blocos_de_aviso(texto: str) -> list[str]:
    """As linhas que abrem um bloco de aviso — cada marcador é um emissor."""
    return [linha for linha in texto.splitlines() if linha.lstrip().startswith(("ℹ️", "⚠️", "✅"))]


@pytest.mark.asyncio
async def test_a_clarifying_answer_with_no_numbers_carries_at_most_one_warning():
    """O caso que motivou a regra: uma resposta que era inteira um pedido de
    clarificação saiu com QUATRO blocos a dizer variações do mesmo, e zero
    números. Cada nota é decidida por uma condição própria e nenhuma sabe o que
    as outras vão dizer — o acumular é estrutural, não um caso isolado.

    A regra: o CORPO leva especificidades (que partes ficaram por servir, que
    frases não têm fonte), o RODAPÉ leva a linha de estado. Uma nota que só
    repete o estado não entra."""
    session = MagicMock()
    state = _com_valor_verificado(
        final_answer="Preciso que escolhas um indicador para comparar.",
        unsupported_parts=["a comparação do uso de energia nuclear"],
        cited_values=[],
        **_searched_the_corpus(excerpt_count=0),
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert len(_blocos_de_aviso(result["final_answer"])) <= 1, result["final_answer"]


@pytest.mark.asyncio
async def test_the_note_stays_when_there_are_numbers_to_speak_about():
    """A nota só sai quando a sua frase distintiva — "os números que contém
    foram mesmo assim verificados" — não é sobre nada. Com números citados e um
    estado que o rodapé não cobre, ela continua a ser o flag da §5.2."""
    session = MagicMock()
    state = _com_valor_verificado(
        final_answer="A queda deveu-se ao mix energético.",
        unsupported_parts=["a explicação causal da queda"],
        **_searched_the_corpus(excerpt_count=0),
    )
    state["grounding"] = _grounding(0.41, unsupported=2)

    with _patched_session_factory(session):
        result = await report.run(state)

    assert catalog.get("note_knowledge_mode", None) in result["final_answer"]


def test_one_indicator_can_serve_more_than_one_request():
    """Medido ao vivo (ADR 238): "compara os seis WGI e explica o significado de
    cada um" decompõe-se em doze intenções sobre SEIS indicadores. O
    `_intent_index_for` atribui cada frase resolvida a UM pedido, pelo que as
    seis intenções de EXPLICAÇÃO ficavam sem candidatos — como se a resolução
    nunca tivesse corrido para elas — e o turno saía `delivered_with_caveats` com
    o `explain_indicator` chamado para as seis."""
    state = _base_state(
        rewritten=SimpleNamespace(
            intents=[
                QuestionIntent(text="compara X", in_scope=True, indicator="Rule of Law"),
                QuestionIntent(text="explica X", in_scope=True, indicator="Rule of Law"),
            ]
        ),
        tool_call_results={
            "call_r": {
                "mentions": [
                    {
                        "phrase": "Rule of Law",
                        "request": 1,
                        "candidates": [{"code": "GOV_WGI_RL.EST"}],
                    }
                ]
            }
        },
        messages=[
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "call_e",
                        "function": {
                            "name": "explain_indicator",
                            "arguments": '{"indicator_code": "GOV_WGI_RL.EST"}',
                        },
                    }
                ],
            }
        ],
    )

    assert report.uncovered_intent_entries(state) == []


def test_a_request_naming_a_split_list_is_served_by_its_parts():
    """ADR 339, D-10 ao vivo: o pedido "explica cada um" nomeava a LISTA, a
    resolução partiu-a, e as menções tinham os nomes das partes — o pedido
    parecia por servir depois das seis explicações."""
    lista = "Voice and Accountability, Rule of Law"
    state = _base_state(
        rewritten=SimpleNamespace(
            intents=[
                QuestionIntent(text="compara", in_scope=True, indicator=lista),
                QuestionIntent(text="explica cada um", in_scope=True, indicator=lista),
            ]
        ),
        tool_call_results={
            "call_r": {
                "mentions": [
                    {
                        "phrase": parte,
                        "request": 1,
                        "split_from": lista,
                        "candidates": [{"code": codigo}],
                    }
                    for parte, codigo in (
                        ("Voice and Accountability", "GOV_WGI_VA.EST"),
                        ("Rule of Law", "GOV_WGI_RL.EST"),
                    )
                ]
            }
        },
        messages=[
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "call_e",
                        "function": {
                            "name": "explain_indicator",
                            "arguments": '{"indicator_code": "GOV_WGI_RL.EST"}',
                        },
                    }
                ],
            }
        ],
    )

    assert report.uncovered_intent_entries(state) == []


def test_an_indicator_that_was_never_resolved_is_still_uncovered():
    """A correcção não pode apagar a regra: um pedido cujo indicador nunca foi
    resolvido continua por cobrir, que é o caso sério."""
    state = _base_state(
        rewritten=SimpleNamespace(
            intents=[
                QuestionIntent(text="explica Y", in_scope=True, indicator="Control of Corruption")
            ]
        ),
        tool_call_results={
            "call_r": {
                "mentions": [
                    {
                        "phrase": "Rule of Law",
                        "request": 1,
                        "candidates": [{"code": "GOV_WGI_RL.EST"}],
                    }
                ]
            }
        },
    )

    assert len(report.uncovered_intent_entries(state)) == 1


def _pedido_de_populacao(chamada: str, argumentos: str) -> dict:
    return _base_state(
        rewritten=SimpleNamespace(
            intents=[
                QuestionIntent(text="população da Etiópia", in_scope=True, indicator="população")
            ]
        ),
        tool_call_results={
            "call_r": {
                "mentions": [
                    {
                        "phrase": "population",
                        "request": 1,
                        "candidates": [],
                        "support_series_code": "SP.POP.TOTL",
                    }
                ]
            }
        },
        messages=[
            {
                "role": "assistant",
                "tool_calls": [
                    {"id": "call_d", "function": {"name": chamada, "arguments": argumentos}}
                ],
            }
        ],
    )


def test_uma_serie_de_apoio_servida_pelo_fetch_denominator_esta_coberta():
    """ADR 369, HD2-01 ao vivo: a variação certa da população, seguida de "esta
    parte não pôde ser respondida" — a quarta vez do modo de falha das ADR
    138/143/251: uma ferramenta passa a servir pedidos e a cobertura não sabe."""
    state = _pedido_de_populacao(
        "fetch_denominator", '{"indicator_code": "SP.POP.TOTL", "country_codes": ["ETH"]}'
    )
    assert report.uncovered_intent_entries(state) == []


def test_uma_serie_de_apoio_nunca_buscada_continua_por_cobrir():
    state = _pedido_de_populacao("answer_system_question", '{"question": "q"}')
    assert len(report.uncovered_intent_entries(state)) == 1


def _turno_com(chamadas: list[tuple[str, dict]]) -> dict:
    """Um turno com estas chamadas, por ordem, e os seus resultados."""
    mensagens, resultados = [], {}
    for i, (nome, resultado) in enumerate(chamadas):
        cid = f"call_{i}"
        mensagens.append(
            {"role": "assistant", "tool_calls": [{"id": cid, "function": {"name": nome}}]}
        )
        resultados[cid] = resultado
    return {"messages": mensagens, "tool_call_results": resultados}


def test_a_data_tool_that_failed_and_never_recovered_is_not_verified():
    """Observado em uso real (ADR 239): três `api_timeout` do Banco Mundial, o
    modelo entregou seis indicadores com "não foi possível obter, posso buscar
    se confirmar", e a resposta saiu `verified` com zero pedidos por cobrir — a
    cobertura não os apanha porque a pergunta não NOMEAVA os indicadores."""
    estado = _turno_com([("fetch_indicator_data", {"error": "api_timeout"})])

    assert report.falhas_de_infraestrutura_por_recuperar(estado) == ["api_timeout"]


def test_a_failure_the_model_recovered_from_is_a_hiccup_not_a_gap():
    """Uma falha seguida de uma chamada bem sucedida à MESMA ferramenta fechou-se
    sozinha. Marcar o turno por isso seria ruído."""
    estado = _turno_com(
        [
            ("fetch_indicator_data", {"error": "api_timeout"}),
            ("fetch_indicator_data", {"bundles": [{"country_code": "PRT"}]}),
        ]
    )

    assert report.falhas_de_infraestrutura_por_recuperar(estado) == []


def test_an_agent_protocol_error_is_not_an_infrastructure_gap():
    """Um id inventado ou um código por resolver é um erro do AGENTE, que ele
    corrige na iteração seguinte — não é a fonte a falhar."""
    estado = _turno_com([("fetch_indicator_data", {"error": "unresolved_indicator_code"})])

    assert report.falhas_de_infraestrutura_por_recuperar(estado) == []


def test_a_named_placeholder_is_counted_as_a_gap_like_any_other():
    """Havia QUATRO padrões para a mesma coisa e divergiam (ADR 240): o
    orquestrador detectava órfãos com `[A-Za-z][A-Za-z0-9_]*`, e o verificador,
    o `report` e o cliente usavam `v\\d+`. Um `{v_year}` escrito pelo modelo e
    não citado não era preenchido, não era contado, e chegava LITERAL ao ecrã."""
    preenchido, por_resolver = report._fill_placeholders(
        "O valor foi {v1} no ano {v_year} (intervalo {range}).",
        [{"placeholder": "v1", "value": 4.2}],
    )

    assert "4.2" in preenchido
    assert por_resolver == ["range", "v_year"]


def test_an_unfilled_placeholder_reaches_the_reader_as_a_dash_not_as_a_slot_name():
    """Entregue ao vivo: "cerca de {v1} pessoas vivem em áreas costeiras de Cabo
    Verde". Não preencher é a metade honesta e fica; mostrar o nome de um
    compartimento interno é a metade que era fuga de implementação (ADR 249)."""
    preenchido, por_resolver = report._fill_placeholders(
        "cerca de {v1} pessoas vivem em áreas costeiras", []
    )

    assert preenchido == "cerca de — pessoas vivem em áreas costeiras"
    assert por_resolver == ["v1"]


def test_the_gap_is_still_counted_after_being_rendered_as_a_dash():
    """A nota, o estado e o log contam as lacunas. Substituir o texto não pode
    fazer a contagem desaparecer."""
    _, por_resolver = report._fill_placeholders(
        "{v1} e {v2} e {v1}", [{"placeholder": "v2", "value": 7.0}]
    )

    assert por_resolver == ["v1"]


# --------------------------------------------------------------------------
# explain_previous_answer SERVE um pedido (ADR 251).


def _estado_que_explicou(indicator: str = "índice de Gini") -> dict:
    """Um turno em que o agente resolveu a menção e explicou a proveniência,
    sem buscar dados — o caminho do M-08."""
    from src.models.contracts import QuestionIntent, RewrittenQuestion

    return {
        "rewritten": RewrittenQuestion(
            standalone_question="De onde vieram os valores do índice de Gini da Etiópia?",
            used_history=True,
            confidence=0.9,
            intents=[
                QuestionIntent(
                    text="De onde vieram os valores do índice de Gini da Etiópia?",
                    in_scope=True,
                    indicator=indicator,
                )
            ],
        ),
        "tool_call_results": {
            "call_r": {
                "mentions": [
                    {
                        "request": 1,
                        "phrase": "índice de Gini",
                        "candidates": [{"code": "SI.POV.GINI"}],
                    }
                ]
            }
        },
        "history_call_results": [
            {"call_f": {"bundles": [{"indicator_code": "SI.POV.GINI", "country_code": "ETH"}]}}
        ],
        "messages": [
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "call_e",
                        "function": {"name": "explain_previous_answer", "arguments": "{}"},
                    }
                ],
            }
        ],
    }


def test_a_request_the_explanation_served_is_not_reported_as_uncovered():
    """Entregue ao vivo: a resposta explicava a proveniência do Gini da Etiópia
    e logo abaixo dizia "esta parte do seu pedido não pôde ser respondida —
    nenhuma ferramenta aqui a conseguiu servir"."""
    assert report.uncovered_intent_entries(_estado_que_explicou()) == []


def test_an_unexplained_indicator_is_still_reported_as_uncovered():
    """A atribuição continua a ser por indicador: a explicação não dá por
    servido um pedido sobre uma série que não estava nos resultados."""
    estado = _estado_que_explicou()
    estado["tool_call_results"]["call_r"]["mentions"][0]["candidates"] = [
        {"code": "EG.ELC.ACCS.ZS"}
    ]

    uncovered = report.uncovered_intent_entries(estado)

    assert [i for i, _ in uncovered] == [1]


def test_the_explainable_codes_come_from_both_this_turn_and_the_earlier_ones():
    estado = _estado_que_explicou()
    estado["tool_call_results"]["call_f2"] = {"indicator_code": "SH.DYN.MORT", "year": "2020"}

    assert report._codigos_explicaveis(estado) == {"SI.POV.GINI", "SH.DYN.MORT"}


# --------------------------------------------------------------------------
# Ano futuro: o que separa o impossível do projetável é nomear um indicador
# (ADR 253).


def _estado_com_intencao(texto: str, *, indicator: str | None, chunks: list | None = None) -> dict:
    from src.models.contracts import QuestionIntent, RewrittenQuestion

    return {
        "rewritten": RewrittenQuestion(
            standalone_question=texto,
            used_history=False,
            confidence=1.0,
            intents=[QuestionIntent(text=texto, in_scope=True, indicator=indicator)],
        ),
        "tool_call_results": {},
        "history_call_results": [],
        "messages": [],
        "out_of_scope": [],
        "unservable_requests": [],
        "retrieved_chunks": chunks or [],
    }


def test_a_future_year_for_an_indicator_value_is_unservable_even_after_a_corpus_search():
    """O F-04: o agente procurou no corpus antes de desistir, e essa busca
    sozinha calava a deteção. A resposta ao utilizador estava certa; o eixo que
    conta a procura por ferramentas é que ficava vazio."""
    estado = _estado_com_intencao(
        "Qual vai ser a taxa de desemprego da Polónia em 2030?",
        indicator="taxa de desemprego",
        chunks=[{"metadata": {"source_file": "ccdr_poland_2024.pdf"}}],
    )

    assert report._unservable_requests(estado) == [
        "Qual vai ser a taxa de desemprego da Polónia em 2030?"
    ]


def test_a_future_year_without_an_indicator_stays_servable_by_the_reports():
    """Os relatórios projetam até 2050. Uma pergunta de cenários não nomeia
    indicador nenhum, e marcá-la como sem ferramenta reportava uma ausência que
    não é ausência."""
    estado = _estado_com_intencao(
        "Que cenários de clima são esperados para a Polónia em 2050?", indicator=None
    )

    assert report._unservable_requests(estado) == []


def test_a_request_resolved_by_its_english_phrase_is_covered():
    """ADR 315, D-08: o pedido 2 ("say which improved more") tem
    `indicator="under-5 mortality"`, e a pré-resolução mandou o `indicator_en`
    "under-5 mortality rate" uma vez, ligado ao pedido 1."""
    state = _base_state(
        rewritten=SimpleNamespace(
            intents=[
                QuestionIntent(
                    text="normalise",
                    in_scope=True,
                    indicator="under-5 mortality",
                    indicator_en="under-5 mortality rate",
                ),
                QuestionIntent(
                    text="say which improved more",
                    in_scope=True,
                    indicator="under-5 mortality",
                    indicator_en="under-5 mortality rate",
                ),
            ]
        ),
        tool_call_results={
            "call_r": {
                "mentions": [
                    {
                        "phrase": "under-5 mortality rate",
                        "request": 1,
                        "candidates": [{"code": "SH.DYN.MORT"}],
                    }
                ]
            }
        },
        messages=[
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "call_f",
                        "function": {
                            "name": "fetch_indicator_data",
                            "arguments": '{"indicator_code": "SH.DYN.MORT"}',
                        },
                    }
                ],
            }
        ],
    )

    assert report.uncovered_intent_entries(state) == []


def test_a_sentence_whose_every_placeholder_failed_is_not_delivered():
    """ADR 321, T-12: "O país com o maior valor é {v1_country}, com {v1} toneladas
    no ano {v1_year}." com os três por preencher saía "é —, com — … no ano —"."""
    texto, saiu = report._sem_frases_sem_valor(
        "Comparei os três países. O maior é {v1_country}, com {v1} toneladas no ano {v1_year}.",
        ["v1_country", "v1", "v1_year"],
    )
    assert saiu is True
    assert texto == "Comparei os três países."


def test_a_sentence_with_one_good_value_keeps_its_gap():
    """D-10: "Portugal {v1}, Singapura {v2}, Argentina {v3}" com o v2 vazio ainda
    dá dois valores verificados."""
    texto, saiu = report._sem_frases_sem_valor(
        "Portugal {v1}, Singapura {v2}, Argentina {v3}.", ["v2"]
    )
    assert saiu is False
    assert "{v2}" in texto


def test_an_em_dash_in_the_prose_is_never_a_gap():
    """O travessão é pontuação do modelo; só um marcador por preencher é lacuna."""
    texto, saiu = report._sem_frases_sem_valor("O Brasil — o maior — emitiu {v1}.", [])
    assert saiu is False and texto == "O Brasil — o maior — emitiu {v1}."


@pytest.mark.asyncio
async def test_an_answer_with_nothing_left_says_what_was_not_answered():
    state = _base_state(
        final_answer="O maior é {v1_country}, com {v1}.",
        cited_values=[],
        rewritten=SimpleNamespace(
            standalone_question="Qual dos três tem as maiores emissões?",
            used_history=False,
            interpretation_note=None,
            intents=[
                QuestionIntent(
                    text="Qual dos três tem as maiores emissões?",
                    in_scope=True,
                    indicator="emissões",
                )
            ],
        ),
    )
    out = await report.run(state)
    assert "O maior é" not in out["final_answer"]
    assert "Qual dos três tem as maiores emissões?" in out["final_answer"]
    assert out["status"] != "verified"


def test_nothing_shaped_like_a_placeholder_reaches_the_reader():
    """ADR 323: `{v1_inputs[0]:year}` chegava literal ao leitor (D-02, N-04), e
    um `{v1:year}` escrito pela reescrita, depois da expansão, também."""
    texto, por_preencher = report._fill_placeholders(
        "Subiu {v1} de {v1_inputs[0]:value} em {v1:year}.",
        [{"placeholder": "v1", "value": 10.98}],
    )
    assert texto == "Subiu 10.98 de — em —."
    assert set(por_preencher) == {"v1_inputs[0]:value", "v1:year"}


def test_a_braced_indicator_code_and_empty_braces_do_not_reach_the_reader():
    """ADR 386: "(1) {EN.GHG.ALL.MT.CE.AR5} Emissões" (HU-01) e "{ }." (HI2-04)."""
    texto, _ = report._fill_placeholders("(1) {EN.GHG.ALL.MT.CE.AR5} Emissões totais", [])
    assert texto == "(1) EN.GHG.ALL.MT.CE.AR5 Emissões totais"
    texto, _ = report._fill_placeholders("aquíferos sobre-explorados { }.", [])
    assert texto == "aquíferos sobre-explorados."


def test_braces_in_prose_are_not_placeholders():
    texto, por_preencher = report._fill_placeholders("O conjunto {Portugal, Espanha}.", [])
    assert texto == "O conjunto {Portugal, Espanha}." and por_preencher == []


def test_a_percent_change_without_its_symbol_gets_it():
    """ADR 330, D-01: "aumentaram {v1} entre 2010 e 2022" saía "aumentaram 15.181
    entre…", que se lia como a unidade do indicador."""
    citado = [
        {"placeholder": "v1", "value": 15.181, "kind": "computed", "source_tool_call_id": "c"}
    ]
    resultados = {"c": {"output": 15.181, "unit": "%"}}
    texto, _ = report._fill_placeholders("aumentaram {v1} entre 2010 e 2022", citado, resultados)
    assert texto == "aumentaram 15.181% entre 2010 e 2022"


def test_the_symbol_is_never_doubled():
    citado = [
        {"placeholder": "v1", "value": 15.181, "kind": "computed", "source_tool_call_id": "c"}
    ]
    resultados = {"c": {"output": 15.181, "unit": "%"}}
    for frase, esperado in (
        ("subiu {v1}% no período", "subiu 15.181% no período"),
        ("subiu {v1} % no período", "subiu 15.181 % no período"),
        ("rose {v1} percent", "rose 15.181 percent"),
        ("subiu {v1} por cento", "subiu 15.181 por cento"),
        ("subiu {v1} pontos percentuais", "subiu 15.181 pontos percentuais"),
    ):
        assert report._fill_placeholders(frase, citado, resultados)[0] == esperado


def test_a_measured_value_of_a_percentage_indicator_gets_its_symbol():
    """ADR 386, HL-12: "35 da população tinha acesso a combustíveis limpos"."""
    citado = [{"placeholder": "v1", "value": 35.0, "kind": "measured", "source_tool_call_id": "f"}]
    resultados = {"f": {"indicator_name": "Access to clean fuels (% of population)"}}
    assert (
        report._fill_placeholders("Em Gana, {v1} da população", citado, resultados)[0]
        == "Em Gana, 35% da população"
    )
    assert (
        report._fill_placeholders("{v1} percent of people", citado, resultados)[0]
        == "35 percent of people"
    )
    sem_percentagem = {"f": {"indicator_name": "Life expectancy at birth, total (years)"}}
    assert report._fill_placeholders("{v1} anos", citado, sem_percentagem)[0] == "35 anos"


def test_the_scale_written_after_a_tonnes_result_is_the_result_s():
    """ADR 386, HD-16: a conta em toneladas por milhão de US$ saía "581.682 Mt"."""
    citado = [
        {"placeholder": "v1", "value": 581.682, "kind": "computed", "source_tool_call_id": "c"}
    ]
    resultados = {"c": {"output": 581.682, "unit": "tonnes CO2e per million US$ of GDP"}}
    assert (
        report._fill_placeholders("emitted {v1} Mt CO2 per million US$", citado, resultados)[0]
        == "emitted 581.682 t CO2 per million US$"
    )
    assert (
        report._fill_placeholders("emitted {v1} tonnes of CO2", citado, resultados)[0]
        == "emitted 581.682 tonnes of CO2"
    )
    em_mt = {"c": {"output": 581.682, "unit": "Mt CO2e"}}
    assert report._fill_placeholders("{v1} Mt", citado, em_mt)[0] == "581.682 Mt"


def test_a_value_that_is_not_a_percentage_is_left_alone():
    citado = [
        {"placeholder": "v1", "value": 7910.0, "kind": "computed", "source_tool_call_id": "c"}
    ]
    resultados = {"c": {"output": 7910.0, "unit": "hectares"}}
    assert (
        report._fill_placeholders("caiu {v1} hectares", citado, resultados)[0]
        == "caiu 7910 hectares"
    )


def test_a_country_placeholder_alone_is_filled():
    citado = [
        {
            "placeholder": "v1_country",
            "value": "África do Sul",
            "field": "country_name",
            "country_code": "ZAF",
        }
    ]
    texto = report._fill_placeholders("{v1_country} teve a maior queda", citado)[0]
    assert texto == "África do Sul teve a maior queda"


def _estado_d10(asks_about: list[str], indefinidos: list[str], locale: str = "pt") -> dict:
    return _base_state(
        locale=locale,
        rewritten=SimpleNamespace(
            intents=[
                QuestionIntent(
                    text="explica e diz as limitações",
                    in_scope=True,
                    indicator="Rule of Law",
                    asks_about=asks_about,
                )
            ]
        ),
        tool_call_results={
            "call_e": {
                "indicator_code": "GOV_WGI_RL.EST",
                "name": "Rule of Law: Estimate",
                "undocumented_fields": indefinidos,
            }
        },
    )


def test_what_was_asked_and_the_catalog_does_not_document_is_said_by_the_server():
    """ADR 340, D-10: as limitações dos WGI não estão no catálogo."""
    nota = report._undocumented_note(
        _estado_d10(["definition", "limitations"], ["limitations_and_exceptions"])
    )
    assert nota == (
        "\n\n- O catálogo do Banco Mundial não documenta as limitações de: Rule of Law: Estimate."
        "\n- O que esta resposta disser sobre isso vem do conhecimento geral do modelo e não foi "
        "verificado."
    )


def test_an_undocumented_attribute_that_was_asked_makes_the_answer_unverified():
    """ADR 341: o modelo escreveu-o de memória em 14 de 14 — o selo `verified`
    cobria prosa sem fonte."""
    estado = _estado_d10(["limitations"], ["limitations_and_exceptions"])
    estado["verification"] = _empty_verification(checked_count=1, verified_count=1)
    assert report._status_for(estado, [], []) == "delivered_with_caveats"
    estado_ok = _estado_d10(["limitations"], ["unit"])
    estado_ok["verification"] = estado["verification"]
    assert report._status_for(estado_ok, [], []) != "delivered_with_caveats"


def test_once_the_judge_read_every_sentence_the_answer_is_not_said_to_be_from_memory():
    """ADR 441: o juiz tirou o que não tinha fonte no catálogo. Fica a verdade
    sobre o catálogo; a frase do conhecimento geral e a reserva caem."""
    estado = _estado_d10(["definition", "limitations"], ["limitations_and_exceptions"])
    estado["sentence_check"] = {"ran": True, "all_sentences": True}
    assert report._undocumented_note(estado) == (
        "\n\n- O catálogo do Banco Mundial não documenta as limitações de: Rule of Law: Estimate."
    )
    estado["verification"] = _empty_verification(checked_count=1, verified_count=1)
    assert report._status_for(estado, [], []) != "delivered_with_caveats"


def test_nothing_is_said_when_it_was_not_asked_or_is_documented():
    assert report._undocumented_note(_estado_d10([], ["limitations_and_exceptions"])) is None
    assert report._undocumented_note(_estado_d10(["limitations"], ["unit"])) is None


def test_every_undocumented_note_exists_in_every_supported_language():
    from src.i18n import catalog
    from src.models.contracts import CATALOG_FIELD_OF

    for atributo in CATALOG_FIELD_OF:
        traducoes = catalog._REPORT_MESSAGES[f"note_undocumented_{atributo}"]
        assert set(catalog.SUPPORTED_LOCALES) <= set(traducoes), atributo


def test_the_undocumented_note_uses_the_short_indicator_name():
    assert (
        report._nome_curto("Voice and Accountability - Governance estimate (approx. -2.5 to +2.5)")
        == "Voice and Accountability"
    )
    assert report._nome_curto("Forest area (% of land area)") == "Forest area"
    assert report._nome_curto("Rule of Law: Estimate") == "Rule of Law: Estimate"


def _excerto(cid: str, titulo: str, seccao: str = "", retido: bool = False) -> dict:
    return {
        "chunk_id": cid,
        "text": "x",
        "score": 0.5,
        "rerank_score": 0.9,
        "metadata": {"title": titulo, "publication_date": "2023-05-02", "section_title": seccao},
        **({"withheld": True} if retido else {}),
    }


def test_the_sources_note_names_document_year_and_section_without_links():
    """ADR 345: escrita pelo servidor; até aqui a atribuição era só a da prosa."""
    from src.models.contracts import GroundingReport, SentenceGrounding

    estado = _base_state(
        locale="pt",
        retrieved_chunks=[
            _excerto("c1", "Brazil CCDR", "4.1. Curbing illegal deforestation"),
            _excerto("c2", "Brazil CCDR", "6. Big opportunities"),
            _excerto("c3", "Angola CCDR", "1. Intro", retido=True),
        ],
        grounding=GroundingReport(
            enabled=True,
            score=0.4,
            sentences=[
                SentenceGrounding(sentence="a", score=0.3, best_chunk_id="c1"),
                SentenceGrounding(sentence="b", score=0.2, best_chunk_id="c1"),
            ],
        ),
    )
    nota = report._sources_note(estado)
    assert nota == (
        "\n\nFontes consultadas:\n- Brazil CCDR (2023) — 4.1. Curbing illegal deforestation"
    )
    assert "http" not in nota


def test_without_grounding_every_received_excerpt_is_listed_and_none_without_corpus():
    estado = _base_state(
        locale="en",
        retrieved_chunks=[_excerto("c1", "Brazil CCDR"), _excerto("c2", "Angola CCDR", "1. Intro")],
    )
    assert report._sources_note(estado) == (
        "\n\nSources consulted:\n- Brazil CCDR (2023)\n- Angola CCDR (2023) — 1. Intro"
    )
    assert report._sources_note(_base_state(retrieved_chunks=[])) is None
    retido = _base_state(retrieved_chunks=[_excerto("c1", "X", retido=True)])
    assert report._sources_note(retido) is None


@pytest.mark.asyncio
async def test_a_documents_request_is_not_reported_unanswered_for_a_removed_figure():
    """ADR 357, I-07: a frase com um número do relatório num marcador sai, mas o
    pedido (sem indicador) foi respondido pelo resto da prosa."""
    pergunta = "Como é que a seca afeta a segurança hídrica em Angola?"
    state = _base_state(
        final_answer="A seca reduz a água disponível. Afetou {v1} pessoas.",
        cited_values=[],
        rewritten=SimpleNamespace(
            standalone_question=pergunta,
            used_history=False,
            interpretation_note=None,
            intents=[QuestionIntent(text=pergunta, in_scope=True)],
        ),
    )
    out = await report.run(state)
    assert "A seca reduz a água disponível." in out["final_answer"]
    assert f"- {pergunta}" not in out["final_answer"]


# --- ADR 361: o servidor cita os atributos curtos que a pergunta pede ---------

_EXPLICADO = {
    "e1": {
        "indicator_code": "AG.LND.FRST.LOSS",
        "name": "Tree Cover Loss (hectares)",
        "periodicity": "Annual",
        "aggregation_method": "Sum",
        "unit": None,
        "undocumented_fields": ["unit"],
    }
}


def _pede(*atributos: str) -> SimpleNamespace:
    return SimpleNamespace(
        standalone_question="q",
        used_history=False,
        interpretation_note=None,
        intents=[QuestionIntent(text="q", in_scope=True, asks_about=list(atributos))],
    )


@pytest.mark.asyncio
async def test_the_server_cites_a_documented_short_attribute_the_question_asks_for():
    """M-09: a periodicidade estava certa em prosa, e nunca era citada."""
    state = _base_state(
        final_answer="O indicador é anual.",
        cited_values=[],
        tool_call_results=_EXPLICADO,
        rewritten=_pede("periodicity", "unit"),
    )
    out = await report.run(state)

    assert "Annual" in out["final_answer"]
    campos = {c["field"] for c in out["cited_values"]}
    assert "periodicity" in campos
    # A unidade não está documentada: não se inventa uma citação para ela.
    assert "unit" not in campos


@pytest.mark.asyncio
async def test_an_attribute_the_model_already_cited_is_not_cited_twice():
    state = _base_state(
        final_answer="Agrega-se por {v1}.",
        cited_values=[
            {
                "placeholder": "v1",
                "value": "Sum",
                "field": "aggregation_method",
                "indicator_code": "AG.LND.FRST.LOSS",
                "source_tool_call_id": "e1",
            }
        ],
        tool_call_results=_EXPLICADO,
        rewritten=_pede("aggregation"),
    )
    out = await report.run(state)

    assert [c["field"] for c in out["cited_values"]].count("aggregation_method") == 1


@pytest.mark.asyncio
async def test_a_long_attribute_is_left_to_the_model_prose():
    state = _base_state(
        final_answer="Mede a perda.",
        cited_values=[],
        tool_call_results={"e1": {**_EXPLICADO["e1"], "long_definition": "A long text."}},
        rewritten=_pede("definition"),
    )
    out = await report.run(state)

    assert "A long text." not in out["final_answer"]


def test_methodology_in_other_fields_is_documented():
    """ADR 381: o Control of Corruption tem a metodologia em `aggregation_method` e
    `other_notes`, com `statistical_methodology` vazio — não há nota nem selo
    de prosa por verificar."""
    so_um = _estado_d10(["methodology"], ["statistical_methodology"])
    assert not report._undocumented_note(so_um)
    so_um["verification"] = _empty_verification(checked_count=1, verified_count=1)
    assert report._status_for(so_um, [], []) == "verified"
    todos = _estado_d10(
        ["methodology"], ["statistical_methodology", "aggregation_method", "other_notes"]
    )
    assert "como é calculado" in report._undocumented_note(todos)


# --- o estado com a prosa conferida (ADR 406) --------------------------------


def _prosa(**campos) -> VerificationReport:
    return _empty_verification(enabled=False, prose_checked=True, **campos)


def test_prose_whose_numbers_all_have_a_source_is_verified():
    state = _base_state(verification=_prosa(prose_number_count=2))

    assert report._status_for(state, [], []) == "verified"


def test_prose_with_a_number_without_source_is_low_confidence_and_says_which():
    state = _base_state(verification=_prosa(prose_number_count=2, prose_unsourced=[7.9]))

    assert report._status_for(state, [], []) == "delivered_with_caveats"
    assert "7.9" in report._caveat_note(state, [])


def test_prose_without_numbers_is_not_called_verified():
    state = _base_state(verification=_prosa(prose_number_count=0))

    assert report._status_for(state, [], []) == "answered_without_values"


def test_verifier_off_without_the_prose_check_stays_completed():
    state = _base_state(verification=_empty_verification(enabled=False))

    assert report._status_for(state, [], []) == "completed"


def test_a_country_mention_does_not_hide_the_shared_indicator_phrase():
    """ADR 443: "…Kenya's… and the difference in Ghana's…" — o Gana era o pedido
    2, os candidatos dele eram só {GHA}, e a diferença calculada saía por responder."""
    state = _base_state(
        rewritten=SimpleNamespace(
            intents=[
                QuestionIntent(text="Kenya", in_scope=True, indicator="access to electricity"),
                QuestionIntent(text="Ghana", in_scope=True, indicator="access to electricity"),
            ]
        ),
        tool_call_results={
            "call_i": {
                "mentions": [
                    {
                        "phrase": "access to electricity",
                        "request": 1,
                        "candidates": [{"code": "EG.ELC.ACCS.ZS"}],
                    }
                ]
            },
            "call_c": {
                "mentions": [
                    {"phrase": "Kenya", "request": 1, "candidates": [{"code": "KEN"}]},
                    {"phrase": "Ghana", "request": 2, "candidates": [{"code": "GHA"}]},
                ]
            },
        },
        messages=[
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "call_f",
                        "function": {
                            "name": "fetch_indicator_data",
                            "arguments": '{"indicator_code": "EG.ELC.ACCS.ZS"}',
                        },
                    }
                ],
            }
        ],
    )

    assert report.uncovered_intent_entries(state) == []


@pytest.mark.parametrize(("quantos", "esperado"), [(2, "numeric"), (0, "none")])
def test_in_prose_the_regime_comes_from_the_numbers_in_the_text(quantos, esperado):
    """Production writes numbers in prose with no structured citations: every
    numeric answer was logged as regime "none" (smoke 2026-12-23, HL-04)."""
    from src.models.contracts import VerificationReport

    state = {
        "cited_values": [],
        "verification": VerificationReport(
            enabled=False,
            checked_count=0,
            verified_count=0,
            prose_checked=True,
            prose_number_count=quantos,
        ),
        "grounding": None,
    }
    assert report._answer_regime(state, knowledge_mode=False) == esperado

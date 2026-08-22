"""Unit tests for src/agents/report.py — the terminal node of the
tool-calling cycle (agent_step -> verify -> report -> END, see
src/agents/graph.py). First real implementation of this agent.
"""

from unittest.mock import MagicMock, patch

import pytest

from src.agents import report
from src.models.contracts import VerificationReport


class _FakeSessionCM:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *args):
        pass


def _patched_session_factory(session):
    return patch.object(report, "get_session_factory", return_value=lambda: _FakeSessionCM(session))


def _empty_verification(**overrides) -> VerificationReport:
    fields = {
        "enabled": True,
        "checked_count": 0,
        "verified_count": 0,
        "corrected_count": 0,
        "divergent_count": 0,
        "unverifiable_source_count": 0,
        "corrections": [],
    }
    fields.update(overrides)
    return VerificationReport(**fields)


def _base_state(**overrides) -> dict:
    state = {
        "trace_id": "trace-1",
        "final_answer": "Portugal's CO2 emissions per capita were 4.2 in 2021.",
        "cited_values": [],
        "verification": _empty_verification(),
        "messages": [],
        "iteration_count": 1,
        "fallback_level": "none",
        "prompt_versions": {},
        "token_usage": {},
    }
    state.update(overrides)
    return state


@pytest.mark.asyncio
async def test_degraded_final_answer_gets_honest_fallback_text():
    session = MagicMock()
    state = _base_state(final_answer=None, fallback_level="no_answer")

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["final_answer"] == report._DEGRADED_FALLBACK_ANSWER
    assert result["answer_lineage"] == []
    assert result["status"] == "degraded"
    assert session.add.call_args[0][0].event_type == "report_degraded"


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

    assert result["final_answer"] == report._DEGRADED_FALLBACK_ANSWER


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

    assert result["final_answer"] == report._TERMINAL_REASON_MESSAGES[terminal_reason]
    assert result["final_answer"] != report._DEGRADED_FALLBACK_ANSWER
    logged = session.add.call_args[0][0]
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
async def test_appends_caveat_note_on_corrections():
    session = MagicMock()
    verification = _empty_verification(
        checked_count=1,
        corrected_count=1,
        corrections=[{"source_tool_call_id": "call_1", "claimed": 999.0, "actual": 4.2}],
    )
    state = _base_state(
        cited_values=[{"value": 4.2, "source_tool_call_id": "call_1", "verified": True}],
        verification=verification,
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert "Verification note" in result["final_answer"]
    assert "999.0" in result["final_answer"]
    assert "4.2" in result["final_answer"]
    assert result["status"] == "verified"


@pytest.mark.asyncio
async def test_no_caveat_when_verification_clean():
    session = MagicMock()
    state = _base_state()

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


@pytest.mark.asyncio
async def test_status_delivered_low_confidence_on_divergence():
    session = MagicMock()
    verification = _empty_verification(checked_count=1, divergent_count=1)
    state = _base_state(
        cited_values=[{"value": 999.0, "source_tool_call_id": "call_1", "verified": False}],
        verification=verification,
    )

    with _patched_session_factory(session):
        result = await report.run(state)

    assert result["status"] == "delivered_low_confidence"
    assert "could not be confirmed" in result["final_answer"]

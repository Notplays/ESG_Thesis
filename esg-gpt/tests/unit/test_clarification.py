"""Unit tests for src/agents/clarification.py (Fase 2.6, IMPLEMENTATION_PLAN.md).

Mocks get_session_factory (same pattern as tests/unit/test_prompts.py) —
no real Postgres needed for this suite. The real interrupt()+resume round
trip through the Postgres checkpointer is covered separately in
tests/integration/ (needs a real checkpointer, not something worth mocking).
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.agents import clarification
from src.agents.clarification import (
    CLARIFICATION_TTL_SECONDS,
    NONE_OF_THESE_VALUE,
    is_clarification_expired,
    record_clarification_chosen,
    record_clarification_expired,
    record_clarification_offered,
    validate_resumed_choice,
    with_decline_option,
)
from src.i18n import catalog
from src.models.contracts import ClarificationOption, ClarificationRequest
from src.models.db import AuditLog
from tests.fixtures.session_patch import patched_session_factory


class _FakeSessionCM:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *args):
        pass


def _patched_session_factory(session):
    # record_clarification_offered reads before it writes (idempotent
    # under interrupt replay), so a mocked session must be awaitable.
    session.execute = AsyncMock(return_value=MagicMock(first=MagicMock(return_value=None)))
    return patched_session_factory(clarification, session)


def _clarification() -> ClarificationRequest:
    return ClarificationRequest(
        type="indicator_ambiguous",
        options=[
            ClarificationOption(value="SP.POP.TOTL", label="Population, total"),
            ClarificationOption(value="SP.POP.GROW", label="Population growth"),
        ],
        trace_id="trace-1",
    )


@pytest.mark.parametrize("locale", ["pt", "en"])
def test_with_decline_option_uses_catalog_label_for_locale(locale):
    options = with_decline_option([], locale=locale)
    decline = next(opt for opt in options if opt.value == NONE_OF_THESE_VALUE)
    assert decline.label == catalog.get("none_of_these", locale)


def test_with_decline_option_falls_back_to_english_when_locale_is_none():
    options = with_decline_option([], locale=None)
    decline = next(opt for opt in options if opt.value == NONE_OF_THESE_VALUE)
    assert decline.label == catalog.get("none_of_these", "en")


def test_validate_resumed_choice_accepts_offered_value():
    assert validate_resumed_choice(_clarification(), "SP.POP.TOTL") is True


def test_validate_resumed_choice_rejects_value_outside_offered_set():
    assert validate_resumed_choice(_clarification(), "EN.ATM.CO2E.PC") is False


@pytest.mark.asyncio
async def test_record_clarification_offered_writes_audit_row():
    session = MagicMock()

    with _patched_session_factory(session):
        await record_clarification_offered("trace-1", "thread-1", _clarification())

    session.add.assert_called_once()
    added = session.add.call_args[0][0]
    assert added.trace_id == "trace-1"
    assert added.thread_id == "thread-1"
    assert added.event_type == "clarification_offered"
    assert added.details["type"] == "indicator_ambiguous"
    assert added.details["options"][0]["value"] == "SP.POP.TOTL"


@pytest.mark.asyncio
async def test_record_clarification_chosen_writes_audit_row():
    session = MagicMock()

    with _patched_session_factory(session):
        await record_clarification_chosen("trace-1", "thread-1", "SP.POP.TOTL")

    added = session.add.call_args[0][0]
    assert added.event_type == "clarification_chosen"
    assert added.details == {"chosen_value": "SP.POP.TOTL"}


@pytest.mark.asyncio
async def test_record_clarification_expired_writes_audit_row():
    session = MagicMock()

    with _patched_session_factory(session):
        await record_clarification_expired("trace-1", "thread-1")

    added = session.add.call_args[0][0]
    assert added.event_type == "clarification_expired"


@pytest.mark.asyncio
async def test_is_clarification_expired_false_when_no_events():
    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)

    with _patched_session_factory(session):
        assert await is_clarification_expired("thread-1") is False


@pytest.mark.asyncio
async def test_is_clarification_expired_false_when_recently_offered():
    row = AuditLog(
        trace_id="t",
        thread_id="thread-1",
        event_type="clarification_offered",
        created_at=datetime.now(UTC),
    )
    session = MagicMock()
    session.scalar = AsyncMock(return_value=row)

    with _patched_session_factory(session):
        assert await is_clarification_expired("thread-1") is False


@pytest.mark.asyncio
async def test_is_clarification_expired_true_when_offered_past_ttl():
    row = AuditLog(
        trace_id="t",
        thread_id="thread-1",
        event_type="clarification_offered",
        created_at=datetime.now(UTC) - timedelta(seconds=CLARIFICATION_TTL_SECONDS + 1),
    )
    session = MagicMock()
    session.scalar = AsyncMock(return_value=row)

    with _patched_session_factory(session):
        assert await is_clarification_expired("thread-1") is True


@pytest.mark.asyncio
async def test_is_clarification_expired_false_when_already_chosen():
    row = AuditLog(
        trace_id="t",
        thread_id="thread-1",
        event_type="clarification_chosen",
        created_at=datetime.now(UTC) - timedelta(seconds=CLARIFICATION_TTL_SECONDS + 1),
    )
    session = MagicMock()
    session.scalar = AsyncMock(return_value=row)

    with _patched_session_factory(session):
        assert await is_clarification_expired("thread-1") is False


@pytest.mark.asyncio
async def test_offering_the_same_clarification_twice_records_one_row():
    """Resuming an interrupt re-runs the whole node, so everything before
    interrupt() executes a second time — measured live as two identical
    audit rows per clarification, doubling any count of how often the
    system asks."""
    session = MagicMock()
    clarification = ClarificationRequest(
        type="indicator_ambiguous",
        options=[ClarificationOption(value="A", label="A")],
        trace_id="t",
    )

    with _patched_session_factory(session):
        await record_clarification_offered("t", "th", clarification)
        # the replay: the row now exists
        session.execute = AsyncMock(return_value=MagicMock(first=MagicMock(return_value=(1,))))
        await record_clarification_offered("t", "th", clarification)

    rows = [c[0][0] for c in session.add.call_args_list if isinstance(c[0][0], AuditLog)]
    assert len(rows) == 1


def _clarificacao() -> ClarificationRequest:
    return ClarificationRequest(
        trace_id="t",
        type="indicator_ambiguous",
        options=[
            ClarificationOption(value="EG.USE.PCAP.KG.OE", label="Uso de energia (kg/pessoa)"),
            ClarificationOption(value="EG.IMP.CONS.ZS", label="Importações de energia, líquidas"),
            ClarificationOption(value="none_of_these", label="Nenhuma destas opções"),
        ],
    )


@pytest.mark.parametrize(
    ("resposta", "esperado"),
    [
        ("EG.IMP.CONS.ZS", "EG.IMP.CONS.ZS"),
        ("Importações de energia, líquidas", "EG.IMP.CONS.ZS"),
        ("IMPORTACOES DE ENERGIA, LIQUIDAS", "EG.IMP.CONS.ZS"),
        ("o segundo", "EG.IMP.CONS.ZS"),
        ("2", "EG.IMP.CONS.ZS"),
        ("the second", "EG.IMP.CONS.ZS"),
        ("nenhuma destas opções", "none_of_these"),
    ],
)
def test_a_choice_is_recognised_by_value_label_or_position(resposta, esperado):
    """A interface mostra o código em letra pequena ao lado de uma etiqueta
    legível e diz "responde com uma das opções" — e as pessoas respondem pela
    etiqueta ou pela ordem. Antes isso contava como "nenhuma destas", o que
    apagava os candidatos todos (ADR 224)."""
    assert clarification.resolve_resumed_choice(_clarificacao(), resposta) == esperado


@pytest.mark.parametrize(
    "resposta",
    [
        "o quinto",  # fora do intervalo não é escolha, é engano
        "entre o primeiro e o segundo",  # dois ordinais são uma pergunta
        "qual é o PIB de Angola?",
        "",
        "energia",  # parcial: nada de correspondência aproximada
    ],
)
def test_anything_else_is_a_new_question_not_a_resume(resposta):
    assert clarification.resolve_resumed_choice(_clarificacao(), resposta) is None

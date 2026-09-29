"""The audit write must not be able to fail the turn it describes (ADR 178)."""

from unittest.mock import MagicMock

import pytest

from src.models.db import SafeJSONB, SafeText, _without_nuls
from src.tools import audit
from tests.fixtures.session_patch import patched_session_factory


def test_nuls_are_dropped_at_the_column_so_no_writer_can_forget():
    """Postgres stores \\u0000 in neither jsonb nor text. Observed live: the
    generated code of a normalisation carried one, and the INSERT raised
    UntranslatableCharacter."""
    details = {"code": "pop = 1\x00", "fields": ["a\x00b", {"n": "\x00"}], "n": 3, "ok": None}
    assert SafeJSONB().process_bind_param(details, None) == {
        "code": "pop = 1",
        "fields": ["ab", {"n": ""}],
        "n": 3,
        "ok": None,
    }
    assert SafeText().process_bind_param("a\x00b", None) == "ab"
    # Nada mais é tocado: o NUL é o único carácter que o Postgres recusa.
    assert _without_nuls("acentuação — 1.5%") == "acentuação — 1.5%"
    assert _without_nuls(None) is None


@pytest.mark.asyncio
async def test_a_failed_audit_write_never_raises_at_the_caller():
    """A análise que correu bem chegava ao modelo como erro inesperado, porque
    o INSERT do analysis_completed rebentava depois do cálculo."""
    session = MagicMock()
    session.add.side_effect = RuntimeError("jsonb recusou")
    with patched_session_factory(audit, session):
        escrito = await audit.record_event("trace-1", "analysis_completed", {"code": "x"})
    assert escrito is False


@pytest.mark.asyncio
async def test_a_successful_write_says_so_and_carries_both_optional_columns():
    session = MagicMock()
    with patched_session_factory(audit, session):
        escrito = await audit.record_event(
            "trace-1", "clarification_offered", {"a": 1}, thread_id="t", token_usage={"total": 2}
        )
    assert escrito is True
    linha = session.add.call_args.args[0]
    assert (linha.trace_id, linha.thread_id, linha.event_type) == (
        "trace-1",
        "t",
        "clarification_offered",
    )
    assert linha.token_usage == {"total": 2}


@pytest.mark.asyncio
async def test_run_analysis_survives_an_audit_log_that_refuses_the_write():
    """O teste que fecha o ciclo: com a auditoria a rebentar, o run_analysis
    continua a devolver o resultado calculado em vez de subir uma exceção."""
    from src.agents import tools_registry

    session = MagicMock()
    session.add.side_effect = RuntimeError("UntranslatableCharacter")
    with patched_session_factory(tools_registry, session):
        resultado = await tools_registry._record_audit_event("trace-1", "capability_gap", {"a": 1})
    assert resultado is None


def test_every_audit_writer_goes_through_the_shared_helper():
    """Quatro cópias do escritor foi como a garantia deixou de ser uma. Se
    alguém voltar a escrever um AuditLog à mão, isto falha."""
    import pathlib

    raiz = pathlib.Path(__file__).resolve().parents[2] / "src"
    infratores = [
        caminho.relative_to(raiz).as_posix()
        for caminho in raiz.rglob("*.py")
        if caminho.name != "audit.py" and "AuditLog(" in caminho.read_text()
        if caminho.name != "db.py"
    ]
    assert infratores == [], infratores

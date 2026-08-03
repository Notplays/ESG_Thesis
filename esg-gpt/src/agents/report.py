"""Report agent. Fase 5 (IMPLEMENTATION_PLAN.md), proposta §6.7. Primeira
implementação real — nó terminal do ciclo de tool-calling (agent_step ->
verify -> report -> END, ver src/agents/orchestrator.py e graph.py).

Nunca reescreve a prosa que o próprio agente já produziu em final_answer —
editar texto livre por regex para substituir um número é frágil (pode
acertar na ocorrência errada, quebrar a gramática) e arriscaria parecer que
o LLM "se corrigiu" sozinho, exatamente o que a verificação existe para
NUNCA fazer (ver src/agents/verifier.py). Em vez disso, qualquer correção/
divergência de verifier.py vira uma nota curta e visível ANEXADA à
resposta — o utilizador vê sempre os dois: o que o agente escreveu e o que
os dados reais confirmam, nunca só o segundo silenciosamente substituído
no primeiro.

Verify-before-release (invariante #7): este nó nunca faz streaming, só
compõe o texto final de uma vez.
"""

import logging

from src.api.db import get_session_factory
from src.models.contracts import LineageEntry
from src.models.db import AuditLog
from src.models.state import ESGQueryState

logger = logging.getLogger(__name__)

_DEGRADED_FALLBACK_ANSWER = "I couldn't get a verified answer to this question."


async def _record_audit_event(trace_id: str, event_type: str, details: dict) -> None:
    session_factory = get_session_factory()
    async with session_factory() as session, session.begin():
        session.add(AuditLog(trace_id=trace_id, event_type=event_type, details=details))
    logger.info(event_type, extra={"trace_id": trace_id})


def _tool_name_for(state: ESGQueryState, tool_call_id: str) -> str | None:
    """tool_call_results só guarda id -> resultado, nunca o nome da
    ferramenta — procurado aqui na mensagem assistant que o gerou, em vez
    de duplicar essa informação num campo de estado à parte."""
    for message in state["messages"]:
        if message.get("role") != "assistant":
            continue
        for tool_call in message.get("tool_calls") or []:
            if tool_call["id"] == tool_call_id:
                return tool_call["function"]["name"]
    return None


def _build_lineage(state: ESGQueryState) -> list[LineageEntry]:
    return [
        LineageEntry(
            value=cited["value"],
            source_tool_call_id=cited["source_tool_call_id"],
            tool_name=_tool_name_for(state, cited["source_tool_call_id"]),
            verified=cited.get("verified", False),
        )
        for cited in (state["cited_values"] or [])
    ]


def _caveat_note(state: ESGQueryState) -> str | None:
    verification = state["verification"]
    if verification is None or not verification.enabled:
        return None

    lines = []
    for correction in verification.corrections:
        lines.append(
            f"- A cited value ({correction['claimed']}) did not match the retrieved data — "
            f"corrected to {correction['actual']}."
        )
    if verification.divergent_count:
        lines.append(
            f"- {verification.divergent_count} cited value(s) could not be confirmed against "
            "the retrieved data and could not be unambiguously corrected."
        )
    if verification.unverifiable_source_count:
        lines.append(
            f"- {verification.unverifiable_source_count} cited value(s) pointed to a tool call "
            "result that could not be found."
        )
    if not lines:
        return None
    return "\n\nVerification note:\n" + "\n".join(lines)


def _status_for(state: ESGQueryState) -> str:
    verification = state["verification"]
    if verification is None or not verification.enabled:
        return "completed"
    if verification.divergent_count or verification.unverifiable_source_count:
        return "delivered_low_confidence"
    return "verified"


async def run(state: ESGQueryState) -> ESGQueryState:
    if state["final_answer"] is None:
        await _record_audit_event(
            state["trace_id"],
            "report_degraded",
            {
                "fallback_level": state["fallback_level"],
                "iteration_count": state["iteration_count"],
            },
        )
        return {
            **state,
            "final_answer": _DEGRADED_FALLBACK_ANSWER,
            "answer_lineage": [],
            "status": "degraded",
        }

    lineage = _build_lineage(state)
    caveat = _caveat_note(state)
    final_answer = state["final_answer"] + caveat if caveat else state["final_answer"]
    status = _status_for(state)

    await _record_audit_event(
        state["trace_id"],
        "report_completed",
        {
            "status": status,
            "prompt_versions": state["prompt_versions"],
            "token_usage": state["token_usage"],
            "lineage": [entry.model_dump() for entry in lineage],
        },
    )

    return {**state, "final_answer": final_answer, "answer_lineage": lineage, "status": status}

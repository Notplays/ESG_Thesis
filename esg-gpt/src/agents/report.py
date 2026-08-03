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

ADR 51 (docs/decisions.md) — catálogo de mensagens mínimas para quando
`final_answer is None`. Desenhado originalmente contra o grafo fixo, onde
QUALQUER agente a jusante (Structured Retrieval, Análise, guardas do
routing) podia terminar sem texto nenhum — daí a tabela original ter ~8
linhas. Pós-ADR 53, a maioria desses casos já não existe: quando uma
ferramenta falha (API em baixo, sem dados, indicador não resolvido), o
LLM VÊ o erro no resultado da ferramenta e normalmente já o explica em
prosa no seu próprio `submit_final_answer` — não fica `final_answer=None`.
Só sobram os casos em que o PRÓPRIO CICLO desiste antes da LLM alguma vez
chegar a escrever uma resposta (`src/agents/orchestrator.py:_degraded`) —
por isso o catálogo agora tem só 3 entradas, uma por `terminal_reason`."""

import logging

from src.api.db import get_session_factory
from src.models.contracts import LineageEntry
from src.models.db import AuditLog
from src.models.state import ESGQueryState

logger = logging.getLogger(__name__)

_DEGRADED_FALLBACK_ANSWER = "I couldn't get a verified answer to this question."

# ADR 51 — texto fixo, sem variação de fraseado, propositadamente seco:
# é uma rede de segurança determinística (sem LLM), não a experiência
# final. Chave = terminal_reason (src/agents/orchestrator.py); qualquer
# valor não catalogado (ou None) cai em _DEGRADED_FALLBACK_ANSWER.
_TERMINAL_REASON_MESSAGES: dict[str, str] = {
    "cost_budget_exceeded": (
        "I wasn't able to reach a complete answer within the allowed number of steps "
        "for this question. Try rephrasing it more narrowly (one country, one indicator, "
        "one year) and ask again."
    ),
    "llm_timeout": (
        "The language model backing this system is temporarily unavailable. Please try "
        "again in a moment."
    ),
    "no_tool_call": (
        "I couldn't decide how to answer this question. Please try rephrasing it."
    ),
}


def _degraded_message(state: ESGQueryState) -> str:
    reason = state.get("terminal_reason")
    return _TERMINAL_REASON_MESSAGES.get(reason, _DEGRADED_FALLBACK_ANSWER)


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
                "terminal_reason": state.get("terminal_reason"),
            },
        )
        return {
            **state,
            "final_answer": _degraded_message(state),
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

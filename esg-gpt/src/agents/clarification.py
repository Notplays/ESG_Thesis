"""Clarificação retomável — mecanismo genérico usado por qualquer nó que
precise de interrupt() + retoma (Planeamento §5.16, Contextualizador
§5.18). Fase 2.6 (IMPLEMENTATION_PLAN.md).

TTL 30 min é aplicado ao NOSSO audit_log, não às tabelas internas do
checkpointer — checkpoints/checkpoint_blobs não têm coluna de timestamp
por linha (confirmado no schema, src/tools/checkpointer.py) e são um
detalhe de implementação da biblioteca, não um contrato estável para
basear TTL. offer/choose/expire ficam registados como eventos de audit
com o mesmo trace_id, reaproveitando a tabela já existente (§5.9) em vez
de inventar uma nova só para isto.

"Resposta validada contra as opções oferecidas: fora do conjunto = nova
pergunta" (§5.16) — validate_resumed_choice é pura (sem I/O) de propósito:
o nó de agente decide o que fazer com False (tratar como pergunta nova),
esta função só diz se bate certo.
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from src.api.db import get_session_factory
from src.models.contracts import ClarificationOption, ClarificationRequest
from src.models.db import AuditLog

logger = logging.getLogger(__name__)

CLARIFICATION_TTL_SECONDS = 30 * 60
CLARIFICATION_EVENT_TYPES = (
    "clarification_offered",
    "clarification_chosen",
    "clarification_expired",
)


async def _record_event(trace_id: str, thread_id: str, event_type: str, details: dict) -> None:
    session_factory = get_session_factory()
    async with session_factory() as session, session.begin():
        session.add(
            AuditLog(trace_id=trace_id, thread_id=thread_id, event_type=event_type, details=details)
        )
    logger.info(event_type, extra={"trace_id": trace_id, "thread_id": thread_id})


async def record_clarification_offered(
    trace_id: str, thread_id: str, clarification: ClarificationRequest
) -> None:
    await _record_event(
        trace_id,
        thread_id,
        "clarification_offered",
        {
            "type": clarification.type,
            "options": [opt.model_dump() for opt in clarification.options],
        },
    )


async def record_clarification_chosen(trace_id: str, thread_id: str, chosen_value: str) -> None:
    await _record_event(trace_id, thread_id, "clarification_chosen", {"chosen_value": chosen_value})


async def record_clarification_expired(trace_id: str, thread_id: str) -> None:
    await _record_event(trace_id, thread_id, "clarification_expired", {})


def validate_resumed_choice(clarification: ClarificationRequest, resumed_value: str) -> bool:
    """§5.16 — fora do conjunto oferecido = nova pergunta, não retoma."""
    return resumed_value in {opt.value for opt in clarification.options}


async def is_clarification_expired(thread_id: str) -> bool:
    """True se o evento de clarificação mais recente deste thread ainda é
    'offered' (nem escolhido nem já marcado expirado) e passou o TTL."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        latest = await session.scalar(
            select(AuditLog)
            .where(
                AuditLog.thread_id == thread_id,
                AuditLog.event_type.in_(CLARIFICATION_EVENT_TYPES),
            )
            .order_by(AuditLog.created_at.desc())
            .limit(1)
        )
    if latest is None or latest.event_type != "clarification_offered":
        return False
    age = datetime.now(UTC) - latest.created_at
    return age > timedelta(seconds=CLARIFICATION_TTL_SECONDS)


# ADR 33 (docs/decisions.md) — pedido direto do utilizador: clarificações
# que pedem para ESCOLHER UM candidato concreto (indicator_ambiguous/
# country_ambiguous) não tinham nenhuma saída segura — uma resposta fora
# do conjunto oferecido rebentava com ValueError não tratado, apesar do
# próprio docstring deste módulo já prometer "fora do conjunto = nova
# pergunta, não retoma". As binárias (confirm/reject em contextualizer.py,
# proceed/refine em structured_retrieval.py) já são seguras por construção
# (fallback implícito para o "else") — não precisam disto.
NONE_OF_THESE_VALUE = "none_of_these"
NONE_OF_THESE_LABEL = "Nenhuma destas opções — quero refinar a pergunta"


class ClarificationDeclined(Exception):
    """Levantada quando o utilizador escolhe NONE_OF_THESE_VALUE — o nó
    chamador apanha isto e devolve um estado terminal limpo (ver
    src/agents/query_planning.py:clarify), nunca um erro não tratado."""


def with_decline_option(options: list[ClarificationOption]) -> list[ClarificationOption]:
    """Acrescenta a opção de escape a uma lista de candidatos concretos —
    mesma ideia do "Other" automático do mecanismo de pergunta ao
    utilizador deste próprio agente (Claude Code)."""
    return [*options, ClarificationOption(value=NONE_OF_THESE_VALUE, label=NONE_OF_THESE_LABEL)]

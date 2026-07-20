"""Garbage-collect clarificações resumíveis abandonadas. Fase 2.6
(IMPLEMENTATION_PLAN.md), proposta §5.16 ("TTL 30 min, limpeza por job").

Corre periodicamente (cron, mesmo padrão de scripts/
sync_indicator_catalog_from_origin.py): para cada thread cujo evento de
clarificação mais recente no audit_log ainda é "offered" e já passou o
TTL, marca "clarification_expired" e apaga o estado LangGraph desse
thread_id (adelete_thread) — sem isto o checkpointer acumula threads
abandonadas para sempre (ninguém volta a pedir esse thread_id).

DISTINCT ON (thread_id) ... ORDER BY thread_id, created_at DESC dá-nos o
evento mais recente por thread numa só query (Postgres; SQLAlchemy
.distinct(col) mapeia para DISTINCT ON quando há expressões).

Run: uv run --env-file .env python -m scripts.cleanup_expired_clarifications
Cron sugerido (a cada 10 min, bem abaixo do TTL de 30 min):
    */10 * * * * cd /home/david/ESG_Thesis/esg-gpt && \
      /home/david/.local/bin/uv run --env-file .env python \
      -m scripts.cleanup_expired_clarifications >> \
      /home/david/ESG_Thesis/esg-gpt/logs/clarification_cleanup.log 2>&1
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from src.agents.clarification import (
    CLARIFICATION_EVENT_TYPES,
    CLARIFICATION_TTL_SECONDS,
    record_clarification_expired,
)
from src.api.db import get_session_factory
from src.api.logging_config import configure_logging
from src.models.db import AuditLog
from src.tools.checkpointer import get_checkpointer


async def _find_expired_thread_ids() -> list[str]:
    session_factory = get_session_factory()
    cutoff = datetime.now(UTC) - timedelta(seconds=CLARIFICATION_TTL_SECONDS)
    async with session_factory() as session:
        rows = (
            await session.execute(
                select(AuditLog.thread_id, AuditLog.event_type, AuditLog.created_at)
                .distinct(AuditLog.thread_id)
                .where(AuditLog.event_type.in_(CLARIFICATION_EVENT_TYPES))
                .order_by(AuditLog.thread_id, AuditLog.created_at.desc())
            )
        ).all()
    return [
        thread_id
        for thread_id, event_type, created_at in rows
        if event_type == "clarification_offered" and created_at < cutoff
    ]


async def main() -> None:
    configure_logging()
    logger = logging.getLogger(__name__)

    thread_ids = await _find_expired_thread_ids()
    if not thread_ids:
        logger.info("clarification_cleanup_none")
        return

    checkpointer = await get_checkpointer()
    for thread_id in thread_ids:
        # trace_id não sobrevive fora do audit original — reaproveitar o
        # thread_id como trace_id do evento de expiração é aceitável aqui
        # porque este evento não pertence a nenhum pedido em curso.
        await record_clarification_expired(trace_id=thread_id, thread_id=thread_id)
        await checkpointer.adelete_thread(thread_id)

    logger.warning("clarification_cleanup_expired", extra={"count": len(thread_ids)})


if __name__ == "__main__":
    asyncio.run(main())

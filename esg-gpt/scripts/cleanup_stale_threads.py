"""Garbage-collect o estado de conversas antigas (checkpoints do LangGraph).

Complementa scripts/cleanup_expired_clarifications.py, que só apaga threads
abandonadas NUMA clarificação pendente. Medido: 9 em cada 10 threads não
têm sequer evento de clarificação — uma conversa que termina normalmente
nunca era apagada por ninguém, e as tabelas de checkpoint não têm limpeza
própria. Este script trata desse caso, o comum.

RETENTION_DAYS = 7, e a razão NÃO é espaço: a base de dados inteira ocupa
~14 MB e o disco tem 45 GB livres, pelo que mesmo dezenas de milhares de
conversas caberiam. É minimização de dados — o estado guarda as perguntas
do utilizador e o percurso que levou a cada resposta, e não há motivo para
o reter depois de a conversa deixar de ser seguida. Sete dias cobrem com
folga qualquer seguimento realista ("explica-me a resposta que me deste
ontem"); passado isso, o que se perde é apenas o percurso — os dados
consultados ficam nos snapshots, permanentes, e o histórico visível ao
utilizador vive no OpenWebUI, não aqui.

A data de cada thread vem do campo `ts` dentro do próprio checkpoint: as
tabelas do checkpointer não têm coluna de data, e o audit_log não serve
(nem todos os eventos trazem thread_id).

Run: uv run --env-file .env python -m scripts.cleanup_stale_threads
Cron sugerido (diário, fora de horas):
    17 4 * * * cd /home/david/ESG_Thesis/esg-gpt && \
      /home/david/.local/bin/uv run --env-file .env python \
      -m scripts.cleanup_stale_threads >> \
      /home/david/ESG_Thesis/esg-gpt/logs/thread_cleanup.log 2>&1
"""

import asyncio
import logging

from sqlalchemy import text

from src.api.db import get_session_factory
from src.api.logging_config import configure_logging
from src.tools.checkpointer import get_checkpointer

RETENTION_DAYS = 7

_STALE_THREADS = text("""
    select thread_id
    from checkpoints
    group by thread_id
    having max((checkpoint->>'ts')::timestamptz) < now() - make_interval(days => :days)
""")


async def _find_stale_thread_ids(days: int) -> list[str]:
    session_factory = get_session_factory()
    async with session_factory() as session:
        rows = (await session.execute(_STALE_THREADS, {"days": days})).all()
    return [row[0] for row in rows]


async def main() -> None:
    configure_logging()
    logger = logging.getLogger(__name__)

    thread_ids = await _find_stale_thread_ids(RETENTION_DAYS)
    if not thread_ids:
        logger.info("thread_cleanup_none", extra={"retention_days": RETENTION_DAYS})
        return

    checkpointer = await get_checkpointer()
    for thread_id in thread_ids:
        # adelete_thread limpa as três tabelas do checkpointer para esta
        # thread; os data_snapshots que ela produziu NÃO são tocados —
        # sobrevivem à conversa por desenho (reprodutibilidade).
        await checkpointer.adelete_thread(thread_id)

    logger.warning(
        "thread_cleanup_deleted",
        extra={"count": len(thread_ids), "retention_days": RETENTION_DAYS},
    )


if __name__ == "__main__":
    asyncio.run(main())

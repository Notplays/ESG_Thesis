"""Retenção de dados: estado de conversas antigas + log de auditoria.

Duas políticas com janelas e justificações DIFERENTES, no mesmo job para
não haver dois crons a fazer manutenção.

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

AUDIT_RETENTION_DAYS = 180, e a diferença de escala face aos 7 dias do
estado é deliberada. O audit_log cresce devagar (medido: 1975 linhas,
1,2 MB em seis semanas — ~100 MB/ano mesmo a dez vezes esta carga), é
sobretudo metainformação analítica (estado, custos, proveniência, código
gerado), e apenas uma minoria dos eventos contém a pergunta do
utilizador. Mais importante: é aqui que vivem os resultados da avaliação
(Fase 7) e os dados dos painéis de análise de domínio — uma janela curta
apagaria a evidência da própria tese. Seis meses cobrem com folga o
cronograma até à escrita.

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
AUDIT_RETENTION_DAYS = 180

# question_trace guarda a pergunta do utilizador e a estrutura derivada
# dela, não telemetria operacional — daí um prazo mais curto que o
# audit_log, pelo mesmo argumento de minimização de dados que fixou os 7
# dias do estado das conversas. Continua muito acima dos 7 dias porque é
# precisamente o que dá sentido às linhas do audit_log que lhe
# sobrevivem: sem ele, uma linha diz que a resposta ficou incompleta e
# nada diz ao quê.
QUESTION_TRACE_RETENTION_DAYS = 90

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


_PRUNE_AUDIT = text("delete from audit_log where created_at < now() - make_interval(days => :days)")
_PRUNE_QUESTION_TRACE = text(
    "delete from question_trace where created_at < now() - make_interval(days => :days)"
)


async def _prune_audit_log(days: int) -> int:
    session_factory = get_session_factory()
    async with session_factory() as session, session.begin():
        result = await session.execute(_PRUNE_AUDIT, {"days": days})
    return result.rowcount or 0


async def _prune_question_trace(days: int) -> int:
    session_factory = get_session_factory()
    async with session_factory() as session, session.begin():
        result = await session.execute(_PRUNE_QUESTION_TRACE, {"days": days})
    return result.rowcount or 0


async def main() -> None:
    configure_logging()
    logger = logging.getLogger(__name__)

    thread_ids = await _find_stale_thread_ids(RETENTION_DAYS)
    if not thread_ids:
        logger.info("thread_cleanup_none", extra={"retention_days": RETENTION_DAYS})
        await _run_audit_retention(logger)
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
    await _run_audit_retention(logger)


async def _run_audit_retention(logger: logging.Logger) -> None:
    deleted = await _prune_audit_log(AUDIT_RETENTION_DAYS)
    if deleted:
        logger.warning(
            "audit_log_pruned",
            extra={"count": deleted, "retention_days": AUDIT_RETENTION_DAYS},
        )
    else:
        logger.info("audit_log_prune_none", extra={"retention_days": AUDIT_RETENTION_DAYS})

    deleted = await _prune_question_trace(QUESTION_TRACE_RETENTION_DAYS)
    if deleted:
        logger.warning(
            "question_trace_pruned",
            extra={"count": deleted, "retention_days": QUESTION_TRACE_RETENTION_DAYS},
        )
    else:
        logger.info(
            "question_trace_prune_none",
            extra={"retention_days": QUESTION_TRACE_RETENTION_DAYS},
        )


if __name__ == "__main__":
    asyncio.run(main())

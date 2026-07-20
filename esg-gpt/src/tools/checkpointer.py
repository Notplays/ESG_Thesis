"""Postgres checkpointer para LangGraph — base da clarificação retomável.
Fase 2.6 (IMPLEMENTATION_PLAN.md), proposta §5.16.

Um pool por processo, mesmo padrão de src/api/db.py. `AsyncPostgresSaver.
from_conn_string()` é um async context manager preso a UMA ligação — fecha
ao sair do `with`, errado para um singleton de processo longo (FastAPI).
Por isso construímos o pool nós próprios e passamo-lo ao construtor:
aceita AsyncConnection OU AsyncConnectionPool (confirmado no source de
langgraph.checkpoint.postgres._ainternal.Conn).

`.setup()` cria as tabelas próprias do checkpointer (checkpoints,
checkpoint_blobs, checkpoint_writes, checkpoint_migrations) — não fazem
parte do schema gerido por Alembic (é infraestrutura da biblioteca em si),
por isso corre aqui, não numa migração, na primeira vez que o processo
pede o checkpointer.

DATABASE_URL usa o dialect SQLAlchemy (`postgresql+psycopg://`); psycopg_
pool fala libpq puro e não entende o `+psycopg` — strip antes de passar.
"""

import os

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

_checkpointer: AsyncPostgresSaver | None = None
_pool: AsyncConnectionPool | None = None


def _conninfo() -> str:
    return os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")


async def get_checkpointer() -> AsyncPostgresSaver:
    global _checkpointer, _pool
    if _checkpointer is None:
        _pool = AsyncConnectionPool(
            conninfo=_conninfo(),
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
            open=False,
        )
        await _pool.open()
        _checkpointer = AsyncPostgresSaver(_pool)
        await _checkpointer.setup()
    return _checkpointer

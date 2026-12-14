"""Postgres checkpointer para LangGraph — base da clarificação retomável.
Fase 2.6, proposta §5.16.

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

ESGQueryState (src/models/state.py) guarda instâncias Pydantic diretamente
(RewrittenQuestion, ClarificationRequest, ...) — é o invariante nº2 do
projeto ("todo agente devolve um Pydantic model"). O serializer msgpack por
omissão do checkpointer recusa-se (com aviso, e bloqueio numa versão
futura) a desserializar tipos não registados explicitamente — risco
genuíno de desserialização arbitrária se fosse aceite por omissão. Como
são os NOSSOS contratos, não classes de terceiros, registam-se
automaticamente todos os BaseModel de src.models.contracts — nenhuma
manutenção manual quando um contrato novo (Fase 3+) passar a viver em
state.
"""

import asyncio
import inspect
import os

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel

from src.models import contracts

_checkpointer: AsyncPostgresSaver | None = None
_pool: AsyncConnectionPool | None = None
# Two requests right after startup both saw None and opened two pools, one of
# them left open with its connections held (ADR 393).
_criacao = asyncio.Lock()


def _conninfo() -> str:
    return os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")


def _state_contract_classes() -> list[type]:
    return [
        obj
        for _name, obj in inspect.getmembers(contracts, inspect.isclass)
        if issubclass(obj, BaseModel) and obj.__module__ == contracts.__name__
    ]


async def get_checkpointer() -> AsyncPostgresSaver:
    global _checkpointer, _pool
    async with _criacao:
        if _checkpointer is not None:
            return _checkpointer
        _pool = AsyncConnectionPool(
            conninfo=_conninfo(),
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
            open=False,
            # Uma ligação parada morre do lado do servidor ou da rede, e o pool
            # entregava-a na mesma: o pedido rebentava com "server closed the
            # connection unexpectedly" e o widget dizia "could not answer right
            # now" depois de uma noite sem perguntas (2026-12-14). `check` testa
            # cada ligação antes de a entregar e troca-a se estiver morta — o
            # `pool_pre_ping` que o motor SQLAlchemy já tem (src/api/db.py).
            # `max_idle` fecha as que ficam paradas antes de chegarem a morrer.
            check=AsyncConnectionPool.check_connection,
            max_idle=300,
        )
        await _pool.open()
        serde = JsonPlusSerializer(allowed_msgpack_modules=_state_contract_classes())
        _checkpointer = AsyncPostgresSaver(_pool, serde=serde)
        await _checkpointer.setup()
    return _checkpointer

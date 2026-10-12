"""Os unitários não tocam em infraestrutura — por construção, não por sorte.

PORQUE ISTO EXISTE. O `deepeval` é um plugin do pytest e carrega o `.env` no
import, pelo que `pytest tests/unit` corria com `DATABASE_URL` e `REDIS_URL`
definidos na máquina de desenvolvimento. Vinte e cinco testes que se chamam
unitários estavam a ler o Postgres e o Redis de dev a sério, e passavam por isso.
No CI não há `.env`: o trabalho `unit` falhava com `KeyError: 'DATABASE_URL'` e
`ConnectionError: localhost:6379` — e estava a falhar há um mês sem se ver,
porque o `needs: lint` o bloqueava antes de chegar a correr.

A convenção do projeto é a do CLAUDE.md: unitários mockam, integração usa
testcontainers. Um unitário que depende de um serviço de pé não é unitário — é
um teste de integração a passar por engano, e o seu resultado depende da máquina.

O QUE ESTA FIXTURE FAZ. Substitui as duas portas de saída (`get_session_factory`
e `get_redis`) por duplos vazios: uma consulta devolve zero linhas, uma leitura
de cache devolve None. Não é para esconder a falta de dados — é para a tornar
DETERMINÍSTICA e igual em todas as máquinas. Um teste que precise de linhas
mocka o que quer, e o seu `with patch(...)` corre depois desta e ganha.
"""

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock

import pytest


class _SessaoVazia:
    """Uma sessão que responde a tudo sem linha nenhuma."""

    async def scalars(self, *_args, **_kwargs):
        resultado = MagicMock()
        resultado.all.return_value = []
        return resultado

    async def scalar(self, *_args, **_kwargs):
        return None

    async def execute(self, *_args, **_kwargs):
        return MagicMock()

    async def commit(self):
        return None

    async def rollback(self):
        return None


@pytest.fixture(autouse=True)
def _sem_infraestrutura(monkeypatch):
    @asynccontextmanager
    async def _sessao():
        yield _SessaoVazia()

    def _fabrica():
        return _sessao

    redis = MagicMock()
    redis.get = AsyncMock(return_value=None)
    redis.setex = AsyncMock(return_value=None)
    redis.set = AsyncMock(return_value=None)
    redis.delete = AsyncMock(return_value=None)
    redis.incr = AsyncMock(return_value=1)
    redis.expire = AsyncMock(return_value=True)

    for modulo in ("src.api.db", "src.tools.resolution", "src.tools.worldbank"):
        monkeypatch.setattr(f"{modulo}.get_session_factory", _fabrica, raising=False)
        monkeypatch.setattr(f"{modulo}.get_redis", lambda: redis, raising=False)

    # O contador de pedidos fica DESLIGADO nos unitários. Ele é por natureza
    # estado partilhado entre pedidos, e num processo de testes isso significa
    # partilhado entre TESTES: ao baixar o limite de 60 para 5 por minuto, dois
    # testes do endpoint passaram a falhar por terem esgotado a quota uns dos
    # outros. Nenhum deles é sobre o limite de pedidos — e um que o fosse tinha
    # de controlar o contador ele mesmo, não herdá-lo do teste anterior.
    from src.api import rate_limit

    monkeypatch.setattr(rate_limit.limiter, "enabled", False)

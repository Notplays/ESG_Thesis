"""O orçamento de tempo do sandbox cobre a CRIAÇÃO do container (ADR 111).

Primeiro teste unitário desta peça — os existentes são de integração e
exigem Docker. Aqui simula-se o `docker run` para exercitar exactamente os
dois caminhos que não tinham cobertura: criação lenta e recolha do processo.
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.tools import sandbox


@pytest.mark.asyncio
async def test_a_slow_container_creation_times_out_instead_of_hanging():
    """A criação estava FORA do wait_for: um daemon do Docker bloqueado
    pendurava o pedido sem tecto nenhum."""

    async def _nunca_cria(*args, **kwargs):
        await asyncio.sleep(10)

    with (
        patch.object(sandbox.asyncio, "create_subprocess_exec", _nunca_cria),
        patch.object(sandbox, "_kill_container", AsyncMock()) as matar,
    ):
        resultado = await asyncio.wait_for(
            sandbox.run_in_sandbox("result = 1", {}, timeout=0.05), timeout=3
        )

    assert resultado.error.startswith("sandbox_timeout")
    assert resultado.output is None
    # Limpo pelo NOME, que é gerado antes de existir processo — é isso que
    # torna o caminho recuperável quando o timeout cai durante a criação.
    matar.assert_awaited_once()


@pytest.mark.asyncio
async def test_a_timed_out_process_is_reaped():
    """O wait_for cancela o communicate, não o processo: sem recolha
    explícita, o filho do `docker run` ficava por aguardar."""

    async def _demora(*_):
        await asyncio.sleep(10)

    proc = MagicMock()
    # Nao AsyncMock com side_effect: esse devolve a corrotina como VALOR, e
    # o await produz um objecto em vez do par (stdout, stderr).
    proc.communicate = _demora
    proc.kill = MagicMock()
    proc.wait = AsyncMock()

    async def _cria(*args, **kwargs):
        return proc

    with (
        patch.object(sandbox.asyncio, "create_subprocess_exec", _cria),
        patch.object(sandbox, "_kill_container", AsyncMock()),
    ):
        resultado = await sandbox.run_in_sandbox("result = 1", {}, timeout=0.05)

    assert resultado.error.startswith("sandbox_timeout")
    proc.kill.assert_called_once()
    proc.wait.assert_awaited_once()

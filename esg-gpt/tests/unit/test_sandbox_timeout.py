"""O cliente do sandbox: o pedido ao executor (ADR 401) e o tecto de lugares.

O contentor em si é do executor (tests/unit/test_executor.py); aqui verifica-se
que a API traduz cada resposta possível do executor no mesmo AnalysisResult de
antes, e que nenhuma falha do executor pendura o pedido ou escapa como exceção.
"""

import asyncio
import json
from unittest.mock import patch

import httpx
import pytest

from src.tools import sandbox


def _executor(handler):
    """Substitui o httpx.AsyncClient por um que responde com `handler`."""
    real = httpx.AsyncClient

    def _factory(*args, **kwargs):
        return real(*args, transport=httpx.MockTransport(handler), **kwargs)

    return patch.object(sandbox.httpx, "AsyncClient", _factory)


async def test_sends_exactly_code_data_timeout_with_the_token(monkeypatch):
    monkeypatch.setenv("SANDBOX_EXECUTOR_TOKEN", "t" * 40)
    monkeypatch.setenv("SANDBOX_EXECUTOR_URL", "http://executor:8100")
    visto = {}

    def handler(request: httpx.Request) -> httpx.Response:
        visto["url"] = str(request.url)
        visto["auth"] = request.headers["Authorization"]
        visto["body"] = json.loads(request.content)
        out = json.dumps({"ok": True, "result": 2.0})
        return httpx.Response(200, json={"returncode": 0, "stdout": out, "stderr": ""})

    with _executor(handler):
        r = await sandbox.run_in_sandbox("result = 2.0", {"v": [1]}, timeout=7)

    assert r.error is None and r.output == 2.0
    assert visto["url"] == "http://executor:8100/run"
    assert visto["auth"] == "Bearer " + "t" * 40
    assert visto["body"] == {"code": "result = 2.0", "data": {"v": [1]}, "timeout": 7}


async def test_executor_timeout_answer_becomes_sandbox_timeout():
    with _executor(lambda _: httpx.Response(200, json={"timeout": True})):
        r = await sandbox.run_in_sandbox("import time; time.sleep(99)", {}, timeout=1)
    assert r.error.startswith("sandbox_timeout") and r.output is None


async def test_a_hung_executor_times_out_instead_of_hanging():
    def handler(request):
        raise httpx.ReadTimeout("hung", request=request)

    with _executor(handler):
        r = await asyncio.wait_for(sandbox.run_in_sandbox("result = 1", {}, timeout=1), 3)
    assert r.error.startswith("sandbox_timeout")


@pytest.mark.parametrize(
    "resposta",
    [httpx.Response(401, json={"error": "unauthorized"}), httpx.Response(200, text="not json")],
)
async def test_executor_errors_are_reported_not_raised(resposta):
    with _executor(lambda _: resposta):
        r = await sandbox.run_in_sandbox("result = 1", {})
    assert r.error.startswith("sandbox_executor_error") and r.output is None


async def test_unreachable_executor_is_reported_not_raised():
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    with _executor(handler):
        r = await sandbox.run_in_sandbox("result = 1", {})
    assert r.error.startswith("sandbox_executor_error")


async def test_nonzero_exit_carries_stderr():
    resp = {"returncode": 137, "stdout": "", "stderr": "OOMKilled"}
    with _executor(lambda _: httpx.Response(200, json=resp)):
        r = await sandbox.run_in_sandbox("result = 1", {})
    assert r.error == "OOMKilled"


async def test_code_error_from_the_wrapper_is_passed_through():
    out = json.dumps({"ok": False, "error": "ZeroDivisionError: division by zero"})
    resp = {"returncode": 0, "stdout": out, "stderr": ""}
    with _executor(lambda _: httpx.Response(200, json=resp)):
        r = await sandbox.run_in_sandbox("result = 1 / 0", {})
    assert "ZeroDivisionError" in r.error


@pytest.mark.asyncio
async def test_only_four_containers_run_at_once():
    """Não havia tecto: N perguntas derivadas simultâneas eram N contentores, e o
    `--memory` limita cada um, não o conjunto. Numa VPS partilhada com o Postgres
    e o Qdrant, o OOM killer do kernel escolhe a vítima — e pode não ser o
    contentor."""
    simultaneos = 0
    pico = 0

    async def _correr_devagar(*_args, **_kwargs):
        nonlocal simultaneos, pico
        simultaneos += 1
        pico = max(pico, simultaneos)
        await asyncio.sleep(0.05)
        simultaneos -= 1
        return sandbox.AnalysisResult(code="result = 1", output=1, stdout="", error=None)

    with patch.object(sandbox, "_correr_no_sandbox", _correr_devagar):
        await asyncio.gather(*(sandbox.run_in_sandbox("result = 1", {}) for _ in range(12)))

    assert pico == sandbox.MAX_SANDBOXES_SIMULTANEOS


@pytest.mark.asyncio
async def test_a_timed_out_container_gives_its_slot_back():
    """Um lugar que não é devolvido no caminho de erro esgota o semáforo ao fim
    de quatro timeouts e pendura todas as análises seguintes — uma avaria pior do
    que a que o semáforo evita."""

    async def _rebenta(*_args, **_kwargs):
        raise TimeoutError

    with patch.object(sandbox, "_correr_no_sandbox", _rebenta):
        for _ in range(sandbox.MAX_SANDBOXES_SIMULTANEOS + 2):
            with pytest.raises(TimeoutError):
                await sandbox.run_in_sandbox("result = 1", {})

    assert sandbox._lugares._value == sandbox.MAX_SANDBOXES_SIMULTANEOS

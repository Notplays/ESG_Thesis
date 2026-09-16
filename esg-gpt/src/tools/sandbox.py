"""Code execution sandbox. Fase 3 (IMPLEMENTATION_PLAN.md), proposta §5.13.

Interface única: run_in_sandbox(code, data, timeout). Implementação:
container efémero `docker run --rm --network none --memory 512m --cpus 1`,
timeout 30s, utilizador sem privilégios, filesystem read-only exceto /tmp.
Código gerado guardado no audit log com trace_id (analysis.py, Fase 3.2);
falha → fallback textual do Supervisor (nunca o sandbox propriamente dito
re-tentado silenciosamente).

Contrato código gerado <-> wrapper (deploy/sandbox/run.py, dentro da
imagem esg-gpt-sandbox — `make sandbox-image` para construir): stdin
recebe {"code": ..., "data": ...} em JSON; o código corre com `pd`
(pandas) e `data` já disponíveis no namespace e deve atribuir a resposta
a uma variável `result` (JSON-serializável) — é o wrapper que a serializa
de volta via stdout, não o código gerado diretamente.

--network none impede QUALQUER instalação em runtime — por isso a imagem
já tem pandas pré-instalado, nunca pip install dentro do container.

`--name` fixo por execução + `docker rm -f` explícito no timeout: matar o
processo cliente (`docker run`, do lado do asyncio) NÃO para o container
em si — o daemon continua a correr independentemente do cliente que o
lançou. Sem isto, um timeout deixava containers órfãos a consumir os
limites de memória/CPU que o lado do cliente já achava "libertados".
`docker rm -f` (não `docker kill`) porque é síncrono até à remoção
completa — `--rm` sozinho remove em segundo plano depois do kill, o que
verificado ao vivo deixa uma janela de corrida onde o container ainda
aparece em `docker ps -a` logo a seguir ao timeout.
"""

import asyncio
import contextlib
import json
import logging
import uuid

from src.models.contracts import AnalysisResult

logger = logging.getLogger(__name__)

SANDBOX_IMAGE = "esg-gpt-sandbox:latest"

_DOCKER_RUN_ARGS = (
    "--rm",
    "-i",
    "--network",
    "none",
    "--memory",
    "512m",
    "--cpus",
    "1",
    "--read-only",
    "--tmpfs",
    "/tmp",  # noqa: S108 — docker CLI arg (tmpfs mount point), not a tempfile path
    "--user",
    "nobody",
    "--cap-drop",
    "ALL",
    "--security-opt",
    "no-new-privileges",
    "-e",
    "PYTHONDONTWRITEBYTECODE=1",
)


async def run_in_sandbox(code: str, data: dict, timeout: float = 30.0) -> AnalysisResult:
    container_name = f"esg-gpt-sandbox-{uuid.uuid4().hex}"
    payload = json.dumps({"code": code, "data": data}).encode()

    # `proc` sai por aqui para o caminho de timeout o poder recolher: quando
    # o wait_for cancela, a coroutine interna já não devolve nada.
    lancado: dict[str, asyncio.subprocess.Process] = {}

    async def _correr() -> tuple[bytes, bytes]:
        proc = await asyncio.create_subprocess_exec(
            "docker",
            "run",
            "--name",
            container_name,
            *_DOCKER_RUN_ARGS,
            SANDBOX_IMAGE,
            "python",
            "/sandbox/run.py",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        lancado["proc"] = proc
        return await proc.communicate(payload)

    # A CRIAÇÃO do container está dentro do orçamento, não só a comunicação
    # (ADR 110): `create_subprocess_exec` era aguardado sem tecto, e um
    # daemon do Docker bloqueado pendurava o pedido para sempre. O nome do
    # container é gerado ANTES de existir processo — é essa a propriedade
    # que permite limpá-lo mesmo quando o timeout cai durante a criação.
    try:
        stdout, stderr = await asyncio.wait_for(_correr(), timeout=timeout)
    except TimeoutError:
        logger.warning(
            "sandbox_timeout", extra={"container_name": container_name, "timeout": timeout}
        )
        await _kill_container(container_name)
        proc = lancado.get("proc")
        if proc is not None:
            # Sem isto o filho do `docker run` fica por recolher: o wait_for
            # cancela o communicate, não o processo.
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            with contextlib.suppress(Exception):
                await proc.wait()
        return AnalysisResult(
            code=code, output=None, stdout="", error=f"sandbox_timeout ({timeout}s)"
        )

    proc = lancado["proc"]

    if proc.returncode != 0:
        error = stderr.decode(errors="replace").strip() or f"sandbox_exit_{proc.returncode}"
        logger.warning(
            "sandbox_nonzero_exit", extra={"returncode": proc.returncode, "error": error}
        )
        return AnalysisResult(
            code=code, output=None, stdout=stdout.decode(errors="replace"), error=error
        )

    try:
        result = json.loads(stdout.decode())
    except json.JSONDecodeError:
        logger.error(
            "sandbox_invalid_output", extra={"stdout": stdout.decode(errors="replace")[:500]}
        )
        return AnalysisResult(
            code=code,
            output=None,
            stdout=stdout.decode(errors="replace"),
            error="sandbox_invalid_output",
        )

    if not result.get("ok"):
        return AnalysisResult(
            code=code,
            output=None,
            stdout=stdout.decode(errors="replace"),
            error=result.get("error", "sandbox_error"),
        )

    return AnalysisResult(
        code=code, output=result.get("result"), stdout=stdout.decode(errors="replace"), error=None
    )


async def _kill_container(name: str) -> None:
    kill = await asyncio.create_subprocess_exec(
        "docker",
        "rm",
        "-f",
        name,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    await kill.wait()

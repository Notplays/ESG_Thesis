"""Code execution sandbox. Fase 3 (IMPLEMENTATION_PLAN.md), proposta §5.13.

Interface única: run_in_sandbox(code, data, timeout). O contentor efémero
(`docker run --network none --read-only --cap-drop ALL`, 128 MB, 64 PIDs) é
lançado pelo EXECUTOR (deploy/executor/, ADR 401), o único componente com o
socket do Docker; esta API só lhe pede {code, data, timeout} por HTTP. As flags
e as razões de cada uma vivem lá. Assim um defeito na API não dá o daemon do
Docker, que é root no host.

Falha → fallback textual do Supervisor (nunca re-tentado em silêncio).

Contrato código gerado <-> wrapper (deploy/sandbox/run.py, dentro da imagem
esg-gpt-sandbox): o código corre com `pd` e `data` no namespace e atribui a
resposta a `result`; o wrapper devolve-a em JSON pelo stdout.
"""

import asyncio
import json
import logging
import os

import httpx

from src.models.contracts import AnalysisResult

logger = logging.getLogger(__name__)

# Fora do compose (avaliações e testes no host) o executor está publicado em
# 127.0.0.1; dentro, a API chega-lhe por http://executor:8100.
DEFAULT_EXECUTOR_URL = "http://127.0.0.1:8100"

# Margem do pedido HTTP sobre o timeout do contentor: o executor aplica o seu e
# remove o contentor; esta só apanha um executor pendurado.
_MARGEM_HTTP_S = 15.0

# Quantos contentores podem correr ao mesmo tempo. NÃO havia tecto nenhum: N
# perguntas derivadas simultâneas eram N contentores, e o `--memory` é um tecto
# por contentor, não um orçamento global. Numa VPS de 8GB partilhada com o
# Postgres, o Qdrant, o Redis e a interface, o pior caso competia por memória com
# os serviços — e o OOM killer do kernel não escolhe o contentor, pode escolher
# o Postgres.
#
# Quatro porque a máquina tem quatro núcleos e cada contentor leva `--cpus 1`:
# o quinto não teria onde correr e só adiantava a disputa. Esperar 30s por um
# cálculo é aceitável; perder a base de dados não é. O executor tem o mesmo
# tecto e recusa (429) o quinto; este semáforo faz esperar em vez de falhar.
# A versão do pandas da imagem do sandbox (deploy/sandbox/Dockerfile), dita ao
# gerador de código (ADR 402). Um teste garante que as duas não divergem.
SANDBOX_PANDAS_VERSION = "3.0.3"

MAX_SANDBOXES_SIMULTANEOS = 4
_lugares = asyncio.Semaphore(MAX_SANDBOXES_SIMULTANEOS)


def is_enabled() -> bool:
    """O sandbox está disponível ao agente?

    Desligá-lo é a condição da H1b (§7.1): "o modelo a calcular de cabeça
    contra o cálculo executado em sandbox sobre dados obtidos". A sub-hipótese
    existe porque saber LER um valor e saber OPERÁ-LO são capacidades
    diferentes, e é a única das quatro sem indício nenhum.

    Com isto desligado, o `run_analysis` sai da lista de ferramentas e o número
    que o modelo calculou chega ao leitor tal como ele o escreveu — o mesmo
    canal da condição (2) da escada, restrito aos valores derivados, porque um
    valor calculado não tem morada em resultado nenhum e é por isso que o
    sandbox existe.

    Ligado por omissão: a configuração que serve pedidos não entrega
    aritmética do modelo."""
    return os.environ.get("SANDBOX_ENABLED", "true").strip().lower() in {"1", "true", "yes"}


async def run_in_sandbox(code: str, data: dict, timeout: float = 30.0) -> AnalysisResult:
    async with _lugares:
        return await _correr_no_sandbox(code, data, timeout)


async def _correr_no_sandbox(code: str, data: dict, timeout: float) -> AnalysisResult:
    url = os.environ.get("SANDBOX_EXECUTOR_URL", DEFAULT_EXECUTOR_URL).rstrip("/") + "/run"
    token = os.environ.get("SANDBOX_EXECUTOR_TOKEN", "")
    try:
        async with httpx.AsyncClient(timeout=timeout + _MARGEM_HTTP_S) as client:
            resp = await client.post(
                url,
                json={"code": code, "data": data, "timeout": timeout},
                headers={"Authorization": f"Bearer {token}"},
            )
        resp.raise_for_status()
        resposta = resp.json()
    except httpx.TimeoutException:
        logger.warning("sandbox_executor_timeout", extra={"timeout": timeout})
        return AnalysisResult(
            code=code, output=None, stdout="", error=f"sandbox_timeout ({timeout}s)"
        )
    except (httpx.HTTPError, ValueError) as exc:
        logger.error("sandbox_executor_error", extra={"error": repr(exc)})
        return AnalysisResult(
            code=code, output=None, stdout="", error=f"sandbox_executor_error: {exc}"
        )

    if resposta.get("timeout"):
        return AnalysisResult(
            code=code, output=None, stdout="", error=f"sandbox_timeout ({timeout}s)"
        )

    returncode = resposta.get("returncode")
    stdout = resposta.get("stdout", "")
    stderr = resposta.get("stderr", "")

    if returncode != 0:
        error = stderr.strip() or f"sandbox_exit_{returncode}"
        logger.warning("sandbox_nonzero_exit", extra={"returncode": returncode, "error": error})
        return AnalysisResult(code=code, output=None, stdout=stdout, error=error)

    try:
        result = json.loads(stdout)
    except json.JSONDecodeError:
        logger.error("sandbox_invalid_output", extra={"stdout": stdout[:500]})
        return AnalysisResult(code=code, output=None, stdout=stdout, error="sandbox_invalid_output")

    if not result.get("ok"):
        return AnalysisResult(
            code=code, output=None, stdout=stdout, error=result.get("error", "sandbox_error")
        )

    return AnalysisResult(code=code, output=result.get("result"), stdout=stdout, error=None)

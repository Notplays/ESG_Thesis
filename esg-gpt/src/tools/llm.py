"""LLM client abstraction. Fase 2.2 (IMPLEMENTATION_PLAN.md), proposta §5.12.

Cliente OpenAI único — Groq (dev) e Azure Foundry (avaliação) são ambos
API-compatíveis OpenAI atrás desta camada (confirmado ao vivo: o endpoint
.../openai/v1 do Azure Foundry fala com o SDK `openai` puro, sem
`AzureOpenAI` dedicado). Troca de provider = env vars, nunca código:
LLM_PROVIDER=groq usa GROQ_API_KEY/LLM_MODEL/LLM_BASE_URL; LLM_PROVIDER=
azure_foundry usa AZURE_FOUNDRY_*. Regista a string EXATA de versão
devolvida pela própria resposta da API (response.model), nunca o que foi
pedido — pode divergir do alias/deployment pedido (proposta §5.8, lineage).

Token count vem de response.usage, não de um tokenizer local: tiktoken
daria contagens erradas para o tokenizer do Llama/Groq.

response_model é imposto via JSON mode (response_format=json_object) + o
próprio schema Pydantic injetado como instrução de sistema — não usa
`instructor` (dependência transitiva de outra lib, não escolhida de
propósito para isto; evita mais uma camada de magia sobre chamadas que
queremos auditar bem).

Retry aqui é só para falhas transitórias (timeout/429/5xx) — 10s×2
(proposta §5.14), mesmo padrão de src/tools/worldbank.py. Falha de
validação Pydantic NÃO é retentada aqui — isso é trabalho do Guardrails
(§5.2, Fase 5, "re-ask máx.2"), uma camada acima.
"""

import asyncio
import json
import logging
import os
from typing import NamedTuple

import openai
from pydantic import BaseModel

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT_SECONDS = 10.0
RETRY_ATTEMPTS = 2

_client: openai.AsyncOpenAI | None = None
_model: str | None = None


class LLMCompletion(NamedTuple):
    parsed: BaseModel
    model_version: str
    token_usage: dict[str, int]


def _provider_config() -> tuple[str, str, str]:
    """Returns (base_url, api_key, model) for the configured LLM_PROVIDER."""
    provider = os.environ.get("LLM_PROVIDER", "groq")
    if provider == "groq":
        return (
            os.environ["LLM_BASE_URL"],
            os.environ["GROQ_API_KEY"],
            os.environ["LLM_MODEL"],
        )
    if provider == "azure_foundry":
        return (
            os.environ["AZURE_FOUNDRY_ENDPOINT"],
            os.environ["AZURE_FOUNDRY_API_KEY"],
            os.environ["AZURE_FOUNDRY_EVAL_DEPLOYMENT"],
        )
    raise ValueError(f"Unknown LLM_PROVIDER: {provider!r}")


def get_client() -> tuple[openai.AsyncOpenAI, str]:
    """Lazy-singleton client + the model/deployment string to send it with."""
    global _client, _model
    if _client is None:
        base_url, api_key, model = _provider_config()
        # max_retries=0: this module owns the retry policy (RETRY_ATTEMPTS
        # below, with its own logging and audit events). The SDK's default
        # of 2 silently multiplied it — measured live, one agent turn spent
        # ~33 minutes retrying because 2 of ours x 3 of the SDK x 10s ran
        # inside a loop of up to MAX_TOOL_ITERATIONS (ADR 104).
        _client = openai.AsyncOpenAI(base_url=base_url, api_key=api_key, max_retries=0)
        _model = model
    return _client, _model


async def complete(
    prompt: str,
    *,
    response_model: type[BaseModel],
    prompt_version: str,
) -> LLMCompletion:
    """Chamada LLM com output validado por response_model. Retry só em
    falhas transitórias (§5.14); falha de validação propaga imediatamente."""
    client, model = get_client()

    schema_instruction = (
        "Respond ONLY with a single JSON object matching this schema, "
        "no prose before or after:\n"
        f"{json.dumps(response_model.model_json_schema())}"
    )
    messages = [
        {"role": "system", "content": schema_instruction},
        {"role": "user", "content": prompt},
    ]

    last_exc: Exception | None = None
    response = None
    for attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            response = await client.chat.completions.create(
                model=model,
                messages=messages,
                response_format={"type": "json_object"},
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
            break
        except (
            openai.APITimeoutError,
            openai.RateLimitError,
            openai.APIConnectionError,
            openai.InternalServerError,
        ) as exc:
            last_exc = exc
            logger.warning(
                "llm_call_retry",
                extra={"model": model, "prompt_version": prompt_version, "attempt": attempt},
            )
            # Backoff is ours now that the SDK's retries are off: without a
            # pause, a rate limit is retried straight into the same wall
            # (same pattern as src/tools/worldbank.py).
            if attempt < RETRY_ATTEMPTS:
                await asyncio.sleep(2 ** (attempt - 1))

    if response is None:
        logger.error(
            "llm_call_timeout",
            extra={"model": model, "prompt_version": prompt_version},
        )
        raise TimeoutError(f"LLM unreachable after {RETRY_ATTEMPTS} attempts") from last_exc

    content = response.choices[0].message.content
    parsed = response_model.model_validate_json(content)

    token_usage = {
        "prompt_tokens": response.usage.prompt_tokens,
        "completion_tokens": response.usage.completion_tokens,
        "total_tokens": response.usage.total_tokens,
    }

    logger.info(
        "llm_call_complete",
        extra={
            "model_version": response.model,
            "prompt_version": prompt_version,
            "token_usage": token_usage,
        },
    )

    return LLMCompletion(parsed=parsed, model_version=response.model, token_usage=token_usage)

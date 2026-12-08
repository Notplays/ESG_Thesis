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
import time
from typing import NamedTuple

import openai
from pydantic import BaseModel, ValidationError

from src.tools import token_meter

logger = logging.getLogger(__name__)

# Medido a 2026-09-16 (ADR 105): com 10s, `agent_step_timeout` disparava em
# produção — as DUAS tentativas excediam o tecto numa chamada de latência
# perfeitamente normal. A chamada de tool-calling leva o esquema das 13
# ferramentas mais um histórico que cresce a cada iteração; não é uma
# chamada pequena, e 10s era um tecto irrealista para ela. 30s dá folga sem
# deixar o pior caso explodir (2 tentativas + backoff = ~61s por chamada).
# PROVISÓRIO: calibrar contra a distribuição de latência que o
# llm_call_duration_ms abaixo passa a registar.
REQUEST_TIMEOUT_SECONDS = 30.0
RETRY_ATTEMPTS = 2
# Quantas vezes se volta a pedir quando a RESPOSTA não cabe no contrato. Três
# e não RETRY_ATTEMPTS: um schema recusado três vezes não se corrige à quarta
# (§6.8 pedia dois re-asks; três é o mesmo espírito com uma margem).
REASK_ATTEMPTS = 3
# Um 429 não é um timeout, e tratá-lo como tal custa respostas. O limite do
# deployment é por MINUTO: a janela rola em segundos ou dezenas de segundos, e
# o backoff genérico esperava 1 segundo e desistia à segunda tentativa.
# Medido (ADR 182): 26 respostas 429 numa corrida de 16 casos, sete turnos
# `degraded` — e nenhum deles era uma falha do sistema a responder, era o ritmo.
# Em produção, o mesmo pico transforma um pico de tráfego numa resposta perdida.
RATE_LIMIT_ATTEMPTS = 5
RATE_LIMIT_MAX_SLEEP_SECONDS = 60.0


def retry_delay(exc: Exception, attempt: int) -> float:
    """Quanto esperar antes de repetir, preferindo o que o SERVIDOR diz.

    O `Retry-After` de um 429 é informação que não temos de adivinhar, e o
    backoff exponencial é a rede para quando ele não vem. Limitado a
    RATE_LIMIT_MAX_SLEEP_SECONDS: um cabeçalho absurdo não deve prender um
    pedido indefinidamente."""
    cabecalho = None
    resposta = getattr(exc, "response", None)
    if resposta is not None:
        cabecalhos = getattr(resposta, "headers", None) or {}
        cabecalho = cabecalhos.get("retry-after") or cabecalhos.get("Retry-After")
    if cabecalho is not None:
        try:
            return min(float(cabecalho), RATE_LIMIT_MAX_SLEEP_SECONDS)
        except (TypeError, ValueError):
            pass
    return min(2.0**attempt, RATE_LIMIT_MAX_SLEEP_SECONDS)


def attempts_for(exc: Exception | None) -> int:
    """Um 429 tem orçamento próprio: esperar que a janela role é razoável,
    insistir num erro de rede cinco vezes não é."""
    return RATE_LIMIT_ATTEMPTS if isinstance(exc, openai.RateLimitError) else RETRY_ATTEMPTS


class SchemaRefused(RuntimeError):
    """O modelo respondeu, e a resposta não cabe no contrato — depois dos
    re-asks. Erro próprio para quem chama poder degradar em vez de morrer."""


# Tecto do `retry-after`: um cabeçalho absurdo não pode pendurar um turno.
MAX_BACKOFF_SECONDS = 65.0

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


def _tracing_ligado() -> bool:
    return os.getenv("LANGSMITH_TRACING", "").strip().lower() == "true"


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
        if _tracing_ligado():
            # ADR 415: each model call becomes an LLM run inside the LangGraph
            # trace, with its messages and tokens. Off (the default), nothing
            # leaves the VPS and the client is the plain one.
            from langsmith.wrappers import wrap_openai

            _client = wrap_openai(_client)
        _model = model
    return _client, _model


def _backoff_seconds(exc: Exception, attempt: int) -> float:
    """Espera antes da tentativa seguinte: o `retry-after` do servidor quando
    existe, senão exponencial. Limitado a MAX_BACKOFF_SECONDS para um
    cabeçalho absurdo não pendurar um turno."""
    cabecalhos = getattr(getattr(exc, "response", None), "headers", None) or {}
    bruto = cabecalhos.get("retry-after")
    if bruto:
        try:
            return min(float(bruto), MAX_BACKOFF_SECONDS)
        except (TypeError, ValueError):
            pass
    return float(2 ** (attempt - 1))


async def complete(
    prompt: str,
    *,
    response_model: type[BaseModel],
    prompt_version: str,
    timeout: float | None = None,
    reasoning_effort: str | None = None,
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
    inicio = time.monotonic()
    # Um schema recusado é uma falha RETENTÁVEL, e a §6.8 já a previa
    # ("Guardrails schema → re-ask×2"). Observado ao vivo (ADR 173): o
    # gpt-5-mini devolveu `{"$comment": "..."}` onde o contrato pede uma
    # string, o ValidationError subiu pelo nó do grafo e matou o turno — 500
    # na fronteira, e nada para quem perguntou. Os re-asks levam a mensagem
    # do erro de volta ao modelo: o que falhou é exactamente o que ele
    # precisa de saber para acertar à segunda.
    reask_messages = list(messages)
    # Dois limites independentes, e o ciclo acomoda o maior: um é sobre a REDE
    # (timeouts, 429) e o outro sobre a FORMA da resposta. Fundi-los fazia com
    # que o terceiro re-ask nunca acontecesse, porque RETRY_ATTEMPTS é 2.
    for attempt in range(1, max(RETRY_ATTEMPTS, REASK_ATTEMPTS) + 1):
        try:
            response = await client.chat.completions.create(
                model=model,
                messages=reask_messages,
                response_format={"type": "json_object"},
                # Por local de chamada (ADR 111): escolher uma ferramenta e
                # gerar código são trabalhos diferentes, e um tecto único
                # não pode servir os dois — medido, a geração de código tem
                # mediana de 46s contra 5.2s do resto.
                timeout=timeout if timeout is not None else REQUEST_TIMEOUT_SECONDS,
                # Por local de chamada, como na escolha de ferramenta (ADR
                # 128): a contextualização da ingestão gastava 384 tokens de
                # raciocínio para escrever duas frases. Só se envia a
                # providers que raciocinam — o Llama do Groq rejeita-o.
                **(
                    {"reasoning_effort": reasoning_effort}
                    if reasoning_effort
                    and os.environ.get("LLM_PROVIDER", "groq") == "azure_foundry"
                    else {}
                ),
            )
            content = response.choices[0].message.content
            parsed = response_model.model_validate_json(content)
            break
        except ValidationError as exc:
            last_exc = exc
            response = None
            logger.warning(
                "llm_schema_reask",
                extra={
                    "model": model,
                    "prompt_version": prompt_version,
                    "attempt": attempt,
                    "errors": exc.errors(include_url=False)[:3],
                },
            )
            if attempt >= REASK_ATTEMPTS:
                # Para de insistir bem antes das tentativas de rede: um
                # schema recusado três vezes não se corrige à quarta, e
                # continuar gasta quota para chegar ao mesmo sítio.
                break
            reask_messages = [
                *messages,
                {"role": "assistant", "content": content},
                {
                    "role": "user",
                    "content": (
                        "Your reply did not match the schema. Fix exactly these errors and "
                        "return the corrected JSON object only, with no prose:\n"
                        f"{json.dumps(exc.errors(include_url=False)[:5], default=str)}"
                    ),
                },
            ]
        except (
            openai.APITimeoutError,
            openai.RateLimitError,
            openai.APIConnectionError,
            openai.InternalServerError,
        ) as exc:
            last_exc = exc
            if attempt >= RETRY_ATTEMPTS:
                break
            logger.warning(
                "llm_call_retry",
                extra={"model": model, "prompt_version": prompt_version, "attempt": attempt},
            )
            # Backoff is ours now that the SDK's retries are off: without a
            # pause, a rate limit is retried straight into the same wall
            # (same pattern as src/tools/worldbank.py).
            #
            # On a 429 the server says HOW LONG to wait, and guessing 1s
            # against a per-minute quota is retrying into the same wall with
            # extra steps — measured on the ingestion, where one call is 64%
            # of the minute's budget (ADR 130).
            await asyncio.sleep(_backoff_seconds(exc, attempt))

    if response is None:
        if isinstance(last_exc, ValidationError):
            # Distinto de um timeout: o modelo respondeu, e o que falhou foi a
            # FORMA. Quem chama trata os dois de maneira diferente — o grafo
            # degrada com `terminal_reason`, e confundi-los esconderia um
            # problema de prompt atrás de um problema de rede.
            logger.error(
                "llm_schema_unrecoverable",
                extra={"model": model, "prompt_version": prompt_version},
            )
            raise SchemaRefused(
                f"{response_model.__name__} not produced after {REASK_ATTEMPTS} re-asks"
            ) from last_exc
        logger.error(
            "llm_call_timeout",
            extra={"model": model, "prompt_version": prompt_version},
        )
        raise TimeoutError(f"LLM unreachable after {RETRY_ATTEMPTS} attempts") from last_exc

    # Sem isto, calibrar o timeout acima é adivinhar: mede-se a latência
    # real por chamada em vez de a inferir dos que falham (ADR 105). Também
    # é a decomposição de latência por passo que a §7.2 pede.
    logger.info(
        "llm_call_complete",
        extra={
            "model": model,
            "prompt_version": prompt_version,
            "duration_ms": round((time.monotonic() - inicio) * 1000),
        },
    )
    token_usage = {
        "prompt_tokens": response.usage.prompt_tokens,
        "completion_tokens": response.usage.completion_tokens,
        "total_tokens": response.usage.total_tokens,
        # A ingestão depende da cache de prompt para ser pagável (ADR 52), e
        # sem este campo medir se ela está a funcionar seria adivinhar pelo
        # custo total. Nem todos os fornecedores o enviam — o Groq não —,
        # daí o getattr em vez do acesso direto.
        "cached_tokens": getattr(
            getattr(response.usage, "prompt_tokens_details", None), "cached_tokens", 0
        )
        or 0,
    }

    logger.info(
        "llm_call_complete",
        extra={
            "model_version": response.model,
            "prompt_version": prompt_version,
            "token_usage": token_usage,
        },
    )

    token_meter.record(
        step=prompt_version.split(":")[0],
        model=response.model,
        prompt_version=prompt_version,
        usage=token_usage,
    )

    return LLMCompletion(parsed=parsed, model_version=response.model, token_usage=token_usage)

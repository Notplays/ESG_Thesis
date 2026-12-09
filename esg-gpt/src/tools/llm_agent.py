"""LLM tool-calling client — the native tool-calling equivalent of
`src/tools/llm.py`'s `complete()`: same client/retry/timeout, but native
`tools=`/`tool_choice` instead of JSON-mode structured output.

Four behaviors confirmed live against both providers this project uses
(Groq `llama-3.3-70b-versatile`, Azure Foundry `gpt-5-mini`) that shaped
this design:

1. `tool_choice="required"` + `parallel_tool_calls=False` reliably produce
   exactly one tool call per turn on both providers.
2. On any turn after the first, Groq rejects the request with
   `tool_use_failed` (400) unless the assistant message with `tool_calls`
   sets `"content": None` EXPLICITLY — the OpenAI spec allows omitting it,
   Groq's parser doesn't. `assistant_tool_call_message` always includes it.
3. Neither provider reliably echoes back the exact `tool_call_id` when
   asked to cite a source later (gpt-5-mini once wrote
   "functions.fetch_indicator_data" instead of a real id) — verification
   must compare by VALUE against the pool of real results, never by id
   (see src/agents/verifier.py).
4. Models will confidently invent a plausible-but-wrong indicator code from
   training memory given the chance (e.g. a total instead of a per-capita
   variant) — `fetch_indicator_data` rejects any code that wasn't actually
   returned by `resolve_indicators_in_question` this conversation.
"""

import asyncio
import json
import logging
import os
import time
from typing import NamedTuple

import openai

from src.models import sanitize
from src.tools import llm, token_meter
from src.tools.llm import get_client

logger = logging.getLogger(__name__)

# Medido a 2026-09-16 (ADR 105): com 10s, `agent_step_timeout` disparava em
# produção — as DUAS tentativas excediam o tecto numa chamada de latência
# perfeitamente normal. A chamada de tool-calling leva o esquema das 13
# ferramentas mais um histórico que cresce a cada iteração; não é uma
# chamada pequena, e 10s era um tecto irrealista para ela. 30s dá folga sem
# deixar o pior caso explodir (2 tentativas + backoff = ~61s por chamada).
# PROVISÓRIO: calibrar contra a distribuição de latência que o
# llm_call_duration_ms abaixo passa a registar.
# 15 s desde o ADR 431: medido em 165 chamadas, p99 de 6,0 s e máximo normal de
# 6 s, com o raciocínio em `minimal` e o histórico curto de hoje. Uma chamada
# pendurada custava 30 s antes da repetição (K-01: 35 s no passo final, a
# repetição respondeu em 5 s).
REQUEST_TIMEOUT_SECONDS = 15.0
RETRY_ATTEMPTS = 2

# Esforço de raciocínio da ESCOLHA DE FERRAMENTA, por local de chamada como
# os timeouts da ADR 111. Medido (ADR 128): por omissão, o gpt-5-mini gasta
# 768 dos 799 tokens de saída a raciocinar para decidir chamar a ferramenta
# que resolve nomes de indicadores — 96% do custo de saída deste passo, que
# por sua vez é o passo mais caro de um turno.
#
# Medido com 4 repetições emparelhadas (ADR 128): os números saíram certos em
# 8 de 8 corridas numéricas, iguais aos da configuração por omissão, a metade
# do custo. Nas interpretativas o ciclo itera mais uma vez, chega à mesma
# resposta, e continua mais barato depois de pagar essas iterações.
#
# Só se envia a modelos que raciocinam: o Llama do Groq rejeita o parâmetro,
# e tê-lo por omissão criaria uma armadilha na troca de provider, que é
# suposto ser só uma variável de ambiente.
REASONING_EFFORT = os.environ.get("TOOL_CHOICE_REASONING_EFFORT", "minimal").strip()
_REASONING_PROVIDERS = {"azure_foundry"}


def _reasoning_kwargs() -> dict:
    if not REASONING_EFFORT:
        return {}
    if os.environ.get("LLM_PROVIDER", "groq") not in _REASONING_PROVIDERS:
        return {}
    return {"reasoning_effort": REASONING_EFFORT}


class ToolCallRequest(NamedTuple):
    id: str
    name: str
    arguments: dict


class AgentTurn(NamedTuple):
    tool_call: ToolCallRequest | None
    model_version: str
    token_usage: dict[str, int]


def _is_transient_tool_use_failed(exc: openai.BadRequestError) -> bool:
    """Groq returns 400 `tool_use_failed` when the model itself generates
    malformed function-call syntax — not a permanent schema error (retrying
    the same request typically produces valid syntax), so it's treated as
    transient. Any other BadRequestError propagates immediately — retrying
    a genuinely invalid schema would never help."""
    body = getattr(exc, "body", None)
    return isinstance(body, dict) and body.get("code") == "tool_use_failed"


async def agent_step(
    messages: list[dict],
    *,
    tools: list[dict],
    prompt_version: str,
) -> AgentTurn:
    """One turn of the tool-calling cycle. Always tool_choice="required" +
    parallel_tool_calls=False — exactly one tool call per graph loop
    iteration (see src/agents/orchestrator.py)."""
    client, model = get_client()

    last_exc: Exception | None = None
    response = None
    inicio = time.monotonic()
    # O limite de tentativas depende do ERRO: um 429 tem orçamento próprio
    # (llm.RATE_LIMIT_ATTEMPTS), porque esperar que a janela do minuto role é
    # razoável e insistir num erro de rede cinco vezes não é (ADR 182).
    for attempt in range(1, max(RETRY_ATTEMPTS, llm.RATE_LIMIT_ATTEMPTS) + 1):
        try:
            response = await client.chat.completions.create(
                model=model,
                messages=messages,
                tools=tools,
                tool_choice="required",
                parallel_tool_calls=False,
                timeout=REQUEST_TIMEOUT_SECONDS,
                **_reasoning_kwargs(),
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
                "agent_step_retry",
                extra={
                    "model": model,
                    "prompt_version": prompt_version,
                    "attempt": attempt,
                    # O tipo do erro (ADR 431): sem ele, um limite de tempo e um
                    # 429 davam a mesma linha e só os tempos os distinguiam.
                    "error": type(exc).__name__,
                    "seconds": round(time.monotonic() - inicio, 1),
                },
            )
            if attempt < llm.attempts_for(exc):
                # Ours, now that the SDK's retries are off (ADR 104). O tempo
                # vem do `Retry-After` quando o servidor o manda.
                await asyncio.sleep(llm.retry_delay(exc, attempt))
            else:
                break
        except openai.BadRequestError as exc:
            if not _is_transient_tool_use_failed(exc):
                raise
            last_exc = exc
            logger.warning(
                "agent_step_retry_tool_use_failed",
                extra={"model": model, "prompt_version": prompt_version, "attempt": attempt},
            )
            if attempt < RETRY_ATTEMPTS:
                # Ours, now that the SDK's retries are off (ADR 104).
                await asyncio.sleep(2 ** (attempt - 1))
            else:
                # O orçamento deste ramo é o genérico: o ciclo vai agora até ao
                # limite do 429, e sem este `break` uma sintaxe malformada era
                # repetida cinco vezes em vez de duas.
                break

    if response is None:
        logger.error("agent_step_timeout", extra={"model": model, "prompt_version": prompt_version})
        raise TimeoutError(f"LLM unreachable after {RETRY_ATTEMPTS} attempts") from last_exc

    logger.info(
        "llm_call_complete",
        extra={
            "model": model,
            "prompt_version": prompt_version,
            "duration_ms": round((time.monotonic() - inicio) * 1000),
        },
    )
    message = response.choices[0].message
    tool_call = None
    if message.tool_calls:
        raw = message.tool_calls[0]
        tool_call = ToolCallRequest(
            id=raw.id,
            name=raw.function.name,
            # Um NUL nos ARGUMENTOS do modelo, limpo aqui e não em cada
            # consumidor. A ADR 179 sanitizou os RESULTADOS das ferramentas e a
            # fronteira do estado, e faltava esta: o `answer_text`, os
            # `cited_values` e os textos fora de âmbito são escritos pelo modelo,
            # entram no estado por este caminho, e o Postgres não representa
            # `\u0000` em coluna nenhuma. Observado na primeira corrida completa
            # do arnês (ADR 182): o caso M-06 morreu com
            # `UntranslatableCharacter` DEPOIS de a resposta estar escrita.
            # `without_nulls` por causa do strict mode (ADR 221): o esquema
            # obriga toda a propriedade a estar em `required`, logo o modelo
            # escreve `null` onde antes omitia. Descartar aqui mantém
            # "ausente" == "não pedido" nas 16 ferramentas, sem as tocar.
            arguments=sanitize.without_nulls(
                sanitize.without_nuls(json.loads(raw.function.arguments))
            ),
        )
    else:
        # Never observed live with tool_choice="required", but there's no
        # contractual guarantee it can't happen — treated as a degradation.
        logger.error(
            "agent_step_no_tool_call", extra={"model": model, "prompt_version": prompt_version}
        )

    token_usage = {
        "prompt_tokens": response.usage.prompt_tokens,
        "completion_tokens": response.usage.completion_tokens,
        "total_tokens": response.usage.total_tokens,
        "cached_tokens": getattr(
            getattr(response.usage, "prompt_tokens_details", None), "cached_tokens", 0
        )
        or 0,
    }
    # É ESTE passo que domina o custo de um turno: o prefixo fixo (esquemas
    # das ferramentas + system prompt) é reenviado a cada iteração do ciclo,
    # até MAX_TOOL_ITERATIONS vezes (ADR 127).
    token_meter.record(
        step="tool_choice",
        model=response.model,
        prompt_version=prompt_version,
        usage=token_usage,
    )

    logger.info(
        "agent_step_complete",
        extra={
            "model_version": response.model,
            "prompt_version": prompt_version,
            "tool_call_name": tool_call.name if tool_call else None,
            "token_usage": token_usage,
        },
    )

    return AgentTurn(tool_call=tool_call, model_version=response.model, token_usage=token_usage)


def assistant_tool_call_message(tool_call: ToolCallRequest) -> dict:
    """Assistant message to append after a tool call. content=None is
    required EXPLICITLY, never omitted (see point 2 in the module
    docstring — Groq rejects the request otherwise)."""
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": tool_call.id,
                "type": "function",
                "function": {"name": tool_call.name, "arguments": json.dumps(tool_call.arguments)},
            }
        ],
    }


def tool_result_message(tool_call_id: str, result: dict) -> dict:
    """O resultado que o modelo lê, com o SEU PRÓPRIO id lá dentro.

    O id já vai no envelope da mensagem, que é onde o protocolo o põe. Mas o
    `run_analysis` exige um `source_tool_call_id`, e para o escrever o modelo
    tinha de o RECORDAR das suas próprias mensagens anteriores em vez de o ler.
    Medido ao vivo (ADR 233): três ids inventados num só turno — um deles,
    `call_q5wI6Y2sK8R1Zl6u`, nem tem o comprimento dos reais — e cinco iterações
    gastas em `unknown_source_tool_call_id` e `unknown_divisor_tool_call_id`.

    Pô-lo no CONTEÚDO transforma a referência numa cópia. É a mesma troca que o
    sistema faz em todo o lado: o modelo aponta para uma morada em vez de
    reproduzir o conteúdo, e a morada tem de estar à vista para ser apontada.
    """
    # Só nos resultados que são ENDEREÇÁVEIS — os que carregam dados que um
    # `source_tool_call_id` pode apontar. Pôr o id em TODOS fez o modelo
    # colá-lo onde não pertence: medido a 2026-10-23, um `explain_indicator`
    # com `indicator_code: "call_vnDIyTch9fX15GFgVPARoQPv::EN.CLC.SPEI.XD"`
    # (ADR 245). Um resultado que ninguém endereça não precisa de mostrar a
    # morada, e mostrá-la é um convite — a lição da ADR 189, outra vez.
    enderecavel = isinstance(result, dict) and any(
        chave in result for chave in ("bundles", "values", "output")
    )
    conteudo = {"tool_call_id": tool_call_id, **result} if enderecavel else result
    return {
        "role": "tool",
        "tool_call_id": tool_call_id,
        "content": json.dumps(conteudo),
    }

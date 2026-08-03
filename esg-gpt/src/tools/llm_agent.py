"""LLM tool-calling client. Substitui o encaminhamento fixo (Supervisor +
grafo estático) por um agente que decide, pergunta a pergunta, que
ferramentas determinísticas chamar — ver o ADR que documenta esta mudança
em docs/decisions.md e o plano em /home/david/.claude/plans/parsed-forging-
tome.md para o desenho completo.

`agent_step()` é o equivalente, para tool-calling, do `complete()` de
`src/tools/llm.py` — mesmo cliente/retry/timeout, forma de chamada
diferente (tools=/tool_choice nativos, não JSON-mode com response_model).

Confirmado ao vivo (smoke-test isolado, antes de construir o resto desta
arquitetura) contra os DOIS fornecedores deste projeto (Groq `llama-3.3-
70b-versatile`, Azure Foundry `gpt-5-mini`):

1. `tool_choice="required"` + `parallel_tool_calls=False` funcionam
   corretamente numa primeira chamada em ambos — sempre exatamente UMA
   tool_call, nunca zero, nunca várias.
2. Numa SEGUNDA chamada (depois de um resultado de ferramenta já ter sido
   devolvido), o Groq falha com `tool_use_failed` (400) a menos que a
   mensagem `assistant` com `tool_calls` inclua `"content": None`
   EXPLICITAMENTE — o SDK/spec da OpenAI permite omitir este campo, o
   parser do Groq não. `assistant_tool_call_message` já inclui isto
   sempre, de propósito.
3. NENHUM dos dois modelos cita de volta o `tool_call_id` exato quando
   pedido para o fazer mais tarde (confirmado: gpt-5-mini escreveu
   "functions.fetch_indicator_data" em vez do id real) — nunca confiar
   que o modelo sabe reportar de que tool_call_id um valor veio;
   `src/agents/verifier.py` compara por VALOR contra o conjunto de
   resultados reais desta conversa, nunca por id.
4. O modelo inventa códigos de indicador plausíveis mas ERRADOS quando
   tem oportunidade (confirmado: devolveu EN.ATM.CO2E.KT, total em
   quilotoneladas, para um pedido de emissões PER CAPITA — vindo da sua
   própria memória, não do catálogo real). Por isso `fetch_indicator_data`
   (src/agents/tools_registry.py) rejeita qualquer indicator_code que não
   tenha sido devolvido por uma chamada anterior a
   `resolve_indicators_in_question` nesta mesma conversa — nunca aceita
   um código escrito livremente pelo modelo.
"""

import json
import logging
from typing import NamedTuple

import openai

from src.tools.llm import get_client

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT_SECONDS = 10.0
RETRY_ATTEMPTS = 2


class ToolCallRequest(NamedTuple):
    id: str
    name: str
    arguments: dict


class AgentTurn(NamedTuple):
    tool_call: ToolCallRequest | None
    model_version: str
    token_usage: dict[str, int]


def _is_transient_tool_use_failed(exc: openai.BadRequestError) -> bool:
    """Achado ao vivo (validação end-to-end pós-ADR 53): Groq devolve 400
    `tool_use_failed` quando o PRÓPRIO MODELO gera sintaxe de function-call
    malformada (confirmado: `<function=submit_final_answer,{...}</function>`
    em vez de tool_calls estruturado) — não é um erro de schema permanente
    (o mesmo pedido, reenviado, tipicamente gera sintaxe válida da vez
    seguinte), por isso é tratado como transitório e re-tentado, ao
    contrário de um BadRequestError genérico (esse propaga imediatamente —
    nunca vale a pena re-tentar um schema realmente inválido)."""
    body = getattr(exc, "body", None)
    return isinstance(body, dict) and body.get("code") == "tool_use_failed"


async def agent_step(
    messages: list[dict],
    *,
    tools: list[dict],
    prompt_version: str,
) -> AgentTurn:
    """Um turno do ciclo de tool-calling. Sempre tool_choice="required" e
    parallel_tool_calls=False — só UMA tool call por iteração do ciclo do
    grafo (ver src/agents/orchestrator.py — é o que torna seguro o único
    nó que chama interrupt() nunca correr misturado com outras chamadas
    no mesmo corpo de nó)."""
    client, model = get_client()

    last_exc: Exception | None = None
    response = None
    for attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            response = await client.chat.completions.create(
                model=model,
                messages=messages,
                tools=tools,
                tool_choice="required",
                parallel_tool_calls=False,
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
                "agent_step_retry",
                extra={"model": model, "prompt_version": prompt_version, "attempt": attempt},
            )
        except openai.BadRequestError as exc:
            if not _is_transient_tool_use_failed(exc):
                raise
            last_exc = exc
            logger.warning(
                "agent_step_retry_tool_use_failed",
                extra={"model": model, "prompt_version": prompt_version, "attempt": attempt},
            )

    if response is None:
        logger.error("agent_step_timeout", extra={"model": model, "prompt_version": prompt_version})
        raise TimeoutError(f"LLM unreachable after {RETRY_ATTEMPTS} attempts") from last_exc

    message = response.choices[0].message
    tool_call = None
    if message.tool_calls:
        raw = message.tool_calls[0]
        tool_call = ToolCallRequest(
            id=raw.id, name=raw.function.name, arguments=json.loads(raw.function.arguments)
        )
    else:
        # Nunca observado ao vivo com tool_choice="required", mas sem
        # garantia contratual nenhuma de que nunca acontece — tratado como
        # degradação, nunca como caminho feliz (mesma disciplina do ADR 50).
        logger.error(
            "agent_step_no_tool_call", extra={"model": model, "prompt_version": prompt_version}
        )

    token_usage = {
        "prompt_tokens": response.usage.prompt_tokens,
        "completion_tokens": response.usage.completion_tokens,
        "total_tokens": response.usage.total_tokens,
    }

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
    """Mensagem assistant a acrescentar ao histórico depois de uma tool
    call, na forma exata que o próximo turno precisa de ver.
    content=None é obrigatório EXPLICITAMENTE, nunca omitido — ver ponto 2
    do docstring do módulo (confirmado ao vivo, tool_use_failed no Groq
    sem isto)."""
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
    return {"role": "tool", "tool_call_id": tool_call_id, "content": json.dumps(result)}

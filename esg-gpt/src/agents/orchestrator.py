"""Orchestrator — o ciclo de tool-calling que substitui o Supervisor + grafo
estático. Ver o plano em /home/david/.claude/plans/parsed-forging-tome.md e
o docstring de src/tools/llm_agent.py para o desenho completo e os achados
ao vivo que o moldaram.

TRÊS nós, não um loop Python — retomar de um interrupt() reexecuta o corpo
INTEIRO do nó onde foi chamado (confirmado ao vivo, ver src/agents/
contextualizer.py), por isso `ask_user_to_clarify` (o único que chama
interrupt()) tem de ser um nó à parte de `agent_step`/`execute_tool`:

    agent_step ──(submit_final_answer / sem tool_call)──▶ verify (verifier.py)
        │
        ├──(ask_user_to_clarify)──▶ ask_user_to_clarify ──▶ agent_step
        │
        └──(qualquer outra ferramenta)──▶ execute_tool ──▶ agent_step

`agent_step` NUNCA despacha a ferramenta em si — só decide qual chamar e
guarda isso em state["pending_tool_call"]; `route_after_agent_step`
(consumido por graph.py) lê esse campo para escolher a aresta. Isto separa
"decidir" de "executar", o que é o que torna seguro reexecutar `agent_step`
sozinho a cada iteração do ciclo sem repetir side effects de rede.
"""

import json
import logging

import openai
from langgraph.types import interrupt

from src.agents.clarification import (
    NONE_OF_THESE_VALUE,
    record_clarification_chosen,
    record_clarification_offered,
    validate_resumed_choice,
)
from src.agents.tools_registry import (
    TOOL_DISPATCH,
    TOOL_SCHEMAS,
    ToolResult,
    build_clarification_request,
)
from src.api.db import get_session_factory
from src.models.db import AuditLog
from src.models.state import ESGQueryState
from src.tools import llm_agent, prompts

logger = logging.getLogger(__name__)

ORCHESTRATOR_PROMPT_NAME = "orchestrator_system"

# Calibrado (2026-08-03) a partir de contagens REAIS observadas nas
# validações ao vivo pós-ADR 53 (docs/decisions.md, ADR 53/54) contra Groq
# e Azure Foundry: o caso mais complexo genuinamente visto (indicador
# ambíguo -> clarifica -> país -> fetch -> run_analysis -> submit_final_
# answer, incl. uma repetição de fetch depois de um timeout real da API do
# World Bank) chegou a iteration_count=6. Valor anterior (8) dava só 2 de
# margem — insuficiente para o próximo caso pior plausível mas ainda não
# observado (indicador E país ambíguos ao mesmo tempo, +1, mais uma
# repetição por falha transitória, +1, já esgotaria os 8 sem sobra
# nenhuma). 12 dá margem confortável (~2x o pior caso real) sem deixar de
# ser um teto rígido — continua a proteger contra um ciclo genuinamente
# descontrolado, só deixa de cortar respostas que estavam quase completas.
# Guarda de fuga contra o LLM nunca convergir para submit_final_answer.
# Falha para "no_answer"/cost_budget_exceeded, nunca para um erro de
# runtime não tratado (recursion_limit do LangGraph seria mais brusco:
# rebentaria graph.ainvoke() inteiro em vez de produzir uma resposta
# degradada honesta).
MAX_TOOL_ITERATIONS = 12


async def _record_audit_event(trace_id: str, event_type: str, details: dict) -> None:
    session_factory = get_session_factory()
    async with session_factory() as session, session.begin():
        session.add(AuditLog(trace_id=trace_id, event_type=event_type, details=details))
    logger.info(event_type, extra={"trace_id": trace_id})


def _degraded(
    state: ESGQueryState,
    *,
    messages: list[dict],
    iteration_count: int,
    prompt_versions: dict,
    terminal_reason: str,
) -> ESGQueryState:
    return {
        **state,
        "messages": messages,
        "iteration_count": iteration_count,
        "prompt_versions": prompt_versions,
        "pending_tool_call": None,
        "final_answer": None,
        "cited_values": [],
        "fallback_level": "no_answer",
        "status": "degraded",
        "terminal_reason": terminal_reason,
    }


async def agent_step(state: ESGQueryState) -> ESGQueryState:
    prompt_versions = state["prompt_versions"]
    if not state["messages"]:
        # Primeira iteração — semeia SÓ a pergunta já contextualizada
        # (invariante #5: history_window nunca chega aqui, só
        # rewritten.standalone_question, o mesmo texto que qualquer outro
        # agente de resposta já recebia).
        question = state["rewritten"].standalone_question
        loaded = await prompts.get_active_prompt(ORCHESTRATOR_PROMPT_NAME)
        prompt_version = f"{loaded.name}:{loaded.version}"
        messages = [{"role": "system", "content": loaded.template.format(question=question)}]
        prompt_versions = {**prompt_versions, "orchestrator_system": prompt_version}
    else:
        messages = state["messages"]

    iteration_count = state["iteration_count"] + 1
    if iteration_count > MAX_TOOL_ITERATIONS:
        logger.error("agent_step_cost_budget_exceeded", extra={"trace_id": state["trace_id"]})
        await _record_audit_event(
            state["trace_id"], "cost_budget_exceeded", {"iterations": iteration_count}
        )
        return _degraded(
            state,
            messages=messages,
            iteration_count=iteration_count,
            prompt_versions=prompt_versions,
            terminal_reason="cost_budget_exceeded",
        )

    try:
        turn = await llm_agent.agent_step(
            messages, tools=TOOL_SCHEMAS, prompt_version=prompt_versions["orchestrator_system"]
        )
    except TimeoutError as exc:
        logger.error("agent_step_llm_timeout", extra={"trace_id": state["trace_id"]})
        await _record_audit_event(state["trace_id"], "llm_timeout", {"error": str(exc)})
        return _degraded(
            state,
            messages=messages,
            iteration_count=iteration_count,
            prompt_versions=prompt_versions,
            terminal_reason="llm_timeout",
        )
    except openai.APIError as exc:
        # Achado ao vivo (validação end-to-end pós-ADR 53): llm_agent.py já
        # re-tenta o caso transitório conhecido (Groq tool_use_failed) e só
        # deixa passar aqui um erro genuinamente não-transitório (ex. schema
        # de ferramenta realmente inválido) — mesma disciplina do ADR 50,
        # nunca deixar uma falha da API rebentar graph.ainvoke() inteiro.
        logger.error(
            "agent_step_llm_api_error",
            extra={"trace_id": state["trace_id"], "error_type": type(exc).__name__},
        )
        await _record_audit_event(
            state["trace_id"], "llm_timeout", {"error": f"{type(exc).__name__}: {exc}"}
        )
        return _degraded(
            state,
            messages=messages,
            iteration_count=iteration_count,
            prompt_versions=prompt_versions,
            terminal_reason="llm_timeout",
        )

    orchestrator_tokens = turn.token_usage["total_tokens"]
    updated_token_usage = {
        **state["token_usage"],
        "orchestrator": state["token_usage"].get("orchestrator", 0) + orchestrator_tokens,
    }

    if turn.tool_call is None:
        # Nunca observado ao vivo com tool_choice="required" (ver
        # src/tools/llm_agent.py), mas sem garantia estrutural nenhuma —
        # tratado como degradação, nunca como caminho feliz (ADR 50).
        logger.error("agent_step_no_tool_call", extra={"trace_id": state["trace_id"]})
        await _record_audit_event(state["trace_id"], "no_tool_call", {})
        result = _degraded(
            state,
            messages=messages,
            iteration_count=iteration_count,
            prompt_versions=prompt_versions,
            terminal_reason="no_tool_call",
        )
        result["token_usage"] = updated_token_usage
        return result

    tool_call = turn.tool_call
    messages = [*messages, llm_agent.assistant_tool_call_message(tool_call)]
    pending_tool_call = {
        "id": tool_call.id,
        "name": tool_call.name,
        "arguments": tool_call.arguments,
    }

    state_out: ESGQueryState = {
        **state,
        "messages": messages,
        "iteration_count": iteration_count,
        "prompt_versions": prompt_versions,
        "token_usage": updated_token_usage,
        "pending_tool_call": pending_tool_call,
    }

    if tool_call.name == "submit_final_answer":
        state_out["pending_tool_call"] = None
        state_out["final_answer"] = tool_call.arguments.get("answer_text")
        state_out["cited_values"] = tool_call.arguments.get("cited_values", [])

    return state_out


def _tool_call_signature(name: str, arguments: dict) -> str:
    return f"{name}:{json.dumps(arguments, sort_keys=True)}"


async def execute_tool(state: ESGQueryState) -> ESGQueryState:
    pending = state["pending_tool_call"]
    if pending is None:
        raise ValueError("execute_tool called without a pending_tool_call")

    signature = _tool_call_signature(pending["name"], pending["arguments"])
    signatures = state["tool_call_signatures"]
    first_call_id = signatures.get(signature)

    if first_call_id is not None:
        # Já visto nesta conversa, palavra por palavra — reaproveita o
        # resultado real em vez de repetir a chamada (rede/DB/LLM), e
        # avisa o agente explicitamente para não continuar a repetir.
        logger.warning(
            "execute_tool_duplicate_call_reused",
            extra={"trace_id": state["trace_id"], "tool_name": pending["name"]},
        )
        content = {**state["tool_call_results"][first_call_id], "note": "duplicate_call_reused"}
        updates: dict = {}
    else:
        try:
            tool_fn = TOOL_DISPATCH[pending["name"]]
            result: ToolResult = await tool_fn(pending["arguments"], state)
        except Exception as exc:  # noqa: BLE001 - never let a tool bug crash the whole graph
            logger.error(
                "execute_tool_unexpected_error",
                extra={
                    "trace_id": state["trace_id"],
                    "tool_name": pending["name"],
                    "error": str(exc),
                },
            )
            await _record_audit_event(
                state["trace_id"],
                "tool_execution_error",
                {"tool_name": pending["name"], "error": f"{type(exc).__name__}: {exc}"},
            )
            content = {
                "error": "tool_execution_error",
                "message": f"{pending['name']} failed unexpectedly: {exc}",
            }
            updates = {}
        else:
            content = result.content
            updates = result.state_updates
        signatures = {**signatures, signature: pending["id"]}

    messages = [*state["messages"], llm_agent.tool_result_message(pending["id"], content)]
    return {
        **state,
        **updates,
        "messages": messages,
        "tool_call_results": {**state["tool_call_results"], pending["id"]: content},
        "tool_call_signatures": signatures,
        "pending_tool_call": None,
    }


async def ask_user_to_clarify(state: ESGQueryState) -> ESGQueryState:
    pending = state["pending_tool_call"]
    if pending is None:
        raise ValueError("ask_user_to_clarify called without a pending_tool_call")

    clarification = build_clarification_request(pending["arguments"], state["trace_id"])
    await record_clarification_offered(state["trace_id"], state["thread_id"], clarification)
    resumed_value = interrupt(clarification.model_dump())
    if not validate_resumed_choice(clarification, resumed_value):
        raise ValueError(f"Resumed value {resumed_value!r} not among offered options")
    await record_clarification_chosen(state["trace_id"], state["thread_id"], resumed_value)

    # ADR 33 (docs/decisions.md): "nenhuma destas" já não interrompe o
    # grafo com uma exceção como fazia no encaminhamento fixo — devolve-se
    # ao próprio agente como mais um resultado de ferramenta, e é ele que
    # decide o próximo passo (refinar a pergunta, tentar outra resolução,
    # ou admitir que não consegue via submit_final_answer). Mais simples e
    # mais alinhado com a filosofia LLM-first do que uma exceção dedicada.
    if resumed_value == NONE_OF_THESE_VALUE:
        content = {
            "declined": True,
            "message": (
                "The user declined every offered option. Do not repeat the same options — "
                "try a different resolution, ask something narrower, or admit via "
                "submit_final_answer that this cannot be resolved."
            ),
        }
    else:
        content = {"chosen_value": resumed_value}

    messages = [*state["messages"], llm_agent.tool_result_message(pending["id"], content)]
    return {
        **state,
        "messages": messages,
        "clarification": None,
        "awaiting_clarification": False,
        "pending_tool_call": None,
    }


def route_after_agent_step(state: ESGQueryState) -> str:
    # submit_final_answer nunca aparece aqui — agent_step já limpa
    # pending_tool_call a None nesse caso antes de devolver o estado.
    pending = state["pending_tool_call"]
    if pending is None:
        return "verify"
    if pending["name"] == "ask_user_to_clarify":
        return "ask_user_to_clarify"
    return "execute_tool"

"""The HTTP entry point into the agent graph (ADR 67).

Until now the graph was only ever driven by hand-built `ainvoke` calls in
tests and throwaway scripts. That worked, but it meant every measurement
exercised a path no real request would take — and one of those scripts
silently answered its own clarifications, producing a wrong answer the
real system would never have produced. This module is the one path a
request actually takes.

Two decisions from ADR 67 are settled here, both about state:

**Only the new turn is sent.** LangGraph merges the request over the
checkpoint, so `tool_call_results`, `history_call_results`,
`tool_call_signatures`, `resolved_indicator_codes`, `prompt_versions` and
`token_usage` must NOT be resent: they carry the conversation. Sending
them as empty (which every test harness does out of habit) would make
`explain_previous_answer` have nothing to explain and would reopen the
anti-hallucination gate on every turn.

**But the per-turn fields MUST be reset.** `agent_step` seeds its system
message only `if not state["messages"]`, so leaving `messages` in place
would make a second question continue the first one's tool-calling loop,
violating invariant #5 (history reaches only the Contextualizer). The two
sets are spelled out below rather than inferred, because getting either
wrong fails silently.

Two further decisions from ADR 67 are settled here, both about the
connection rather than the state:

**A client that disconnects does not cancel the turn** (ADR 67, point 2).
The graph runs in a task the request only *watches*, via `asyncio.shield`.
A closed tab therefore loses the response but never leaves the checkpoint
half-written mid tool-loop, and `report` still runs — so the turn still
reaches `question_trace`. The cost is that an abandoned turn still spends
its tool calls and tokens; a half-written checkpoint would be worse,
because the next turn on that thread resumes into it.

**Progress streams; the answer does not** (ADR 67, point 4, invariant #7).
`/v1/chat/stream` emits one `progress` event per graph node entered and
nothing else until the end, where a single `result` (or `clarification`)
event carries the answer `verify` already released. Node names map to
stable phase tokens rather than to prose, so the client renders them in
the user's language and we do not carry another set of strings across 47
locales.
"""

import asyncio
import json
import logging
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from langgraph.types import Command
from pydantic import BaseModel, Field

from src.agents import report
from src.agents.graph import RECURSION_LIMIT, build_graph
from src.agents.orchestrator import _RECUSAS as _FLAGS_DE_RECUSA
from src.api.access import ensure_budget, record_spend
from src.api.auth import get_current_user
from src.api.db import get_redis
from src.api.rate_limit import DEFAULT_RATE_LIMIT, limiter
from src.i18n import catalog
from src.models.contracts import Turn
from src.models.db import User
from src.models.state import ESGQueryState
from src.tools.checkpointer import get_checkpointer

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1", tags=["chat"])


class ChatRequest(BaseModel):
    thread_id: str = Field(max_length=64)
    # 1000 caracteres: em 9 736 mensagens reais, 99 % têm até 165 e a maior tem 734.
    # Mais do que isto só servia para gastar tokens do Contextualizador ou colar
    # um bloco de instruções numa mensagem (2026-12-15).
    message: str | None = Field(default=None, max_length=1000)
    # The answer to a clarification this thread is waiting on. Mutually
    # exclusive with `message`: a thread cannot start a new question and
    # answer a pending one in the same request.
    resume: str | None = Field(default=None, max_length=256)
    # `Turn`, não `dict` (ADR 113): o estado declara list[Turn] e o
    # Contextualizador faz `turn.content` — com dicionários crus rebentava
    # com AttributeError dentro do grafo. Validar aqui devolve 422 na
    # fronteira, que é o que um contrato de fronteira serve para fazer.
    # Teto no número de turnos, como no tamanho da `message`: o Contextualizador
    # corta para ~2000 tokens antes do modelo, mas o pedido inteiro fica no estado
    # da conversa, e sem teto quem chama a API diretamente podia mandar milhares.
    history_window: list[Turn] | None = Field(default=None, max_length=20)
    locale: str | None = Field(default=None, max_length=16)


class ChatResponse(BaseModel):
    thread_id: str
    trace_id: str
    status: str
    answer: str | None = None
    clarification: dict | None = None
    fallback_level: str | None = None
    lineage: list[dict] = Field(default_factory=list)
    # A língua em que a resposta foi escrita, detetada da pergunta (ADR 139).
    locale: str | None = None
    # O rodapé, já traduzido. Escrito aqui e não pelo cliente: é o texto que
    # fala de fiabilidade, e o catálogo do servidor tem 47 línguas revistas
    # contra as quatro que caberiam num ficheiro de deploy (ADR 153). Mesmo
    # princípio das notas do relatório — a redação é nossa, nunca do modelo.
    status_note: str | None = None
    # Como escrever um {vN} que não foi preenchido, na língua da resposta.
    gap_label: str | None = None
    # Perguntas que o leitor pode enviar a seguir, quando o discovery as propôs
    # (ADR 456). O widget mostra-as como botões que enviam a pergunta.
    suggested_questions: list[str] = Field(default_factory=list)


# Carried across turns by the checkpoint — never sent by a request.
_CONVERSATION_KEYS = (
    "tool_call_results",
    "history_call_results",
    "tool_call_signatures",
    "resolved_indicator_codes",
    "prompt_versions",
    "token_usage",
)


def _fresh_conversation_state() -> dict[str, Any]:
    return {
        "tool_call_results": {},
        "history_call_results": [],
        "tool_call_signatures": {},
        "resolved_indicator_codes": [],
        "prompt_versions": {},
        "token_usage": {},
    }


def _new_turn_state(request: ChatRequest, *, user_sub: str, trace_id: str) -> dict[str, Any]:
    """Everything a new question resets. Anything absent here is inherited
    from the checkpoint, which is the point."""
    return {
        "raw_message": request.message,
        "thread_id": request.thread_id,
        "trace_id": trace_id,
        "request_started_at": time.time(),
        "user_sub": user_sub,
        "locale": request.locale,
        "history_window": request.history_window,
        "rewritten": None,
        "messages": [],
        "iteration_count": 0,
        "orchestrator_llm_calls": 0,
        # Reiniciado a cada TURNO, ao contrário das assinaturas que o
        # acompanham: uma repetição do turno anterior não compra orçamento
        # neste (ADR 237).
        "duplicate_calls": 0,
        "duplicate_signatures": {},
        "pending_tool_call": None,
        "terminal_reason": None,
        "final_answer": None,
        "cited_values": None,
        "out_of_scope": [],
        "unsupported_parts": [],
        "unservable_requests": [],
        "suggested_follow_ups": [],
        "suggested_questions": [],
        "unmatched_mentions": [],
        # TODAS as recusas são uma por TURNO (ADR 372). Só a de cobertura era
        # reposta aqui; com o checkpointer, as outras ficavam True depois do
        # primeiro disparo e nunca mais disparavam nos turnos seguintes da
        # mesma conversa.
        **{chave: False for chave in _FLAGS_DE_RECUSA},
        "retrieved_chunks": [],
        "tool_latency": {},
        "verification": None,
        "grounding": None,
        "sentence_check": None,
        "answer_lineage": None,
        "fallback_level": "none",
        "status": "pending",
    }


async def _thread_has_history(checkpointer, config: dict) -> bool:
    return await checkpointer.aget_tuple(config) is not None


# Graph nodes mapped to phase tokens. Tokens, not sentences: the client
# renders them in the user's language, and nothing here has to be
# translated 47 times.
_PHASES = {
    "contextualize": "understanding",
    "confirm_context": "confirming",
    "agent_step": "thinking",
    "execute_tool": "fetching",
    "ask_user_to_clarify": "clarifying",
    "coverage_retry": "completing",
    "verify": "verifying",
    "report": "finalising",
}


def _reject_ambiguous_request(body: ChatRequest) -> None:
    if (body.message is None) == (body.resume is None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Send exactly one of `message` (a new question) or `resume` (an answer to a "
            "pending clarification).",
        )


# One turn at a time per thread. Two resumes landing together wrote two values
# for the same channel in one step, and LangGraph refused every later call on
# that thread (found 2026-12-09, a visitor double-clicking an option). The TTL
# covers the edge's 300 s read timeout; the lock is freed when the turn ends.
_TURN_LOCK_TTL_S = 330


def _turn_lock_key(config: dict) -> str:
    """Per thread; for a site visitor, per VISITOR, across all their threads.

    The balance is checked before the turn and charged after it, so parallel
    turns on different threads each passed the check and together overshot the
    credit (security review, 2026-12-09). One turn at a time bounds the
    overshoot to one turn. Visitor ids are `v-<hex>` (ADR 437)."""
    chave = config["configurable"]["thread_id"]
    user_id = chave.split(":", 1)[0]
    if user_id.startswith("v-"):
        return f"chat:turn:{user_id}"
    return f"chat:turn:{chave}"


async def _take_thread(config: dict, trace_id: str) -> bool:
    try:
        return bool(
            await get_redis().set(_turn_lock_key(config), trace_id, nx=True, ex=_TURN_LOCK_TTL_S)
        )
    except Exception:  # noqa: BLE001 - Redis down must not take the chat down with it
        logger.warning("chat_turn_lock_unavailable", exc_info=True)
        return True


async def _free_thread(config: dict, trace_id: str) -> None:
    try:
        redis = get_redis()
        key = _turn_lock_key(config)
        held = await redis.get(key)
        if held is not None and (held.decode() if isinstance(held, bytes) else held) == trace_id:
            await redis.delete(key)
    except Exception:  # noqa: BLE001 - the TTL frees it anyway
        logger.warning("chat_turn_unlock_failed", exc_info=True)


async def _reject_resume_without_question(graph: Any, config: dict) -> None:
    """A resume only answers a clarification the thread is parked on.

    The widget sent a second resume when an option was clicked twice; with
    nothing pending the graph ran the last turn again, and the visitor paid
    for the same answer twice. The server refuses it before the graph.
    """
    snapshot = await graph.aget_state(config)
    if not snapshot.interrupts:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "no_pending_clarification"},
        )


async def _payload_for(
    body: ChatRequest, checkpointer, config: dict, *, user_sub: str, trace_id: str
) -> Any:
    if body.resume is not None:
        # ADR 414: the latency of a resumed turn counts from the resume.
        return Command(resume=body.resume, update={"request_started_at": time.time()})
    turn = _new_turn_state(body, user_sub=user_sub, trace_id=trace_id)
    if not await _thread_has_history(checkpointer, config):
        turn |= _fresh_conversation_state()
    return turn


async def _detached(coro: Any) -> Any:
    """Run `coro` in a task the caller only watches.

    `shield` is what makes a client disconnect lose the response instead of
    killing the turn: cancelling the await leaves the inner task running to
    its own completion, so the checkpoint is only ever written by a node
    that finished (ADR 67, point 2).
    """
    task = asyncio.ensure_future(coro)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        logger.info("chat_client_disconnected_turn_continues")
        raise


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


_PERGUNTA_POR_TIPO = {
    "indicator_ambiguous": "clarification_prompt_indicator",
    "country_ambiguous": "clarification_prompt_country",
}


def _pergunta_da_clarificacao(clarificacao: dict, locale: str | None) -> str:
    """A pergunta, com a FRASE que ficou ambígua quando a há.

    "Preciso de esclarecer uma coisa" não diz qual: o leitor via três
    indicadores de água sem saber qual das suas palavras os motivou. A frase
    existia no servidor e não saía de lá (ADR 234).

    A moldura genérica fica para os tipos que não são sobre uma frase —
    `topic_broad`, `low_coverage`, `incompatible`, `context_confirmation` — e
    para uma clarificação que o próprio modelo peça sem nomear a menção.
    """
    if clarificacao.get("type") == "catalog_theme":
        return catalog.get("clarification_prompt_theme", locale)
    chave = _PERGUNTA_POR_TIPO.get(clarificacao.get("type"))
    mencao = (clarificacao.get("mention") or "").strip()
    if chave and mencao:
        return catalog.get(chave, locale, mention=mencao)
    return catalog.get("clarification_prompt", locale)


def _status_note(result: dict) -> str | None:
    """A frase do rodapé para este estado, na língua da resposta.

    `verified` sem um único valor citado não pode dizer que os números foram
    confirmados — é verdade vazia e mentira prática (ADR 135). O servidor
    decide-o aqui, onde sabe se houve linhagem, em vez de o cliente o
    inferir."""
    status = result.get("status")
    # Com o verificador desligado não há linhagem: o que se conferiu foram os
    # números escritos na prosa, e o `report` só dá `verified` se houver algum
    # e todos tiverem fonte (ADR 406).
    prosa_conferida = getattr(result.get("verification"), "prose_checked", False)
    if (
        status == "verified"
        and not prosa_conferida
        and not (result.get("answer_lineage") or [])
        and not report.texto_confirmado_pelo_juiz(result)
    ):
        status = "answered_without_values"
    try:
        return catalog.get(f"status_{status}", result.get("locale"))
    except KeyError:
        # Um estado novo sem frase no catálogo não pode derrubar a resposta:
        # o cliente mostra-o em bruto, que é melhor do que escondê-lo — e
        # melhor ainda do que um 500 (ADR 153).
        logger.warning("chat_status_without_note", extra={"status": status})
        return None


def _response_payload(result: dict, *, thread_id: str, trace_id: str) -> ChatResponse:
    interrupts = result.get("__interrupt__")
    if interrupts:
        # Verify-before-release (invariant #7) applies to answers, not to
        # questions: a clarification is returned as data for the client to
        # render, and the thread stays parked on the checkpoint until a
        # `resume` arrives or the TTL job reaps it.
        return ChatResponse(
            thread_id=thread_id,
            trace_id=trace_id,
            status="awaiting_clarification",
            # A moldura vai JÁ TRADUZIDA, como o rodapé e o rótulo de lacuna:
            # estava fixa em português no Pipe, e uma clarificação em italiano
            # saía com a instrução em português (ADR 226). O cliente é um
            # ficheiro colado à mão numa base de dados e não é sítio para uma
            # tabela de 47 línguas — a redação é nossa, aqui.
            clarification={
                **interrupts[0].value,
                "prompt": _pergunta_da_clarificacao(interrupts[0].value, result.get("locale")),
                "hint": catalog.get("clarification_hint", result.get("locale")),
            },
            locale=result.get("locale"),
            status_note=catalog.get("status_pending", result.get("locale")),
        )
    return ChatResponse(
        thread_id=thread_id,
        trace_id=trace_id,
        status=result["status"],
        answer=result.get("final_answer"),
        fallback_level=result.get("fallback_level"),
        lineage=[entry.model_dump() for entry in (result.get("answer_lineage") or [])],
        locale=result.get("locale"),
        status_note=_status_note(result),
        gap_label=catalog.get("gap_value_not_available", result.get("locale")),
        suggested_questions=list(result.get("suggested_questions") or []),
    )


def checkpoint_key(user_id: str, thread_id: str) -> str:
    """The checkpoint belongs to the key that created it (ADR 393).

    `thread_id` is chosen by the client. Keyed by it alone, anyone who sent
    another conversation's id continued it: answered its pending
    clarification, or asked "where did that number come from?" and read its
    tool results. On the public site every visitor shares one key, so the id
    stays a secret the server generates; this prefix keeps the roles apart."""
    return f"{user_id}:{thread_id}"


async def _preparar_turno(
    request: Request, body: ChatRequest, user: User
) -> tuple[Any, Any, dict, str]:
    """What both endpoints do before running the graph."""
    _reject_ambiguous_request(body)
    # Um visitante do site sem saldo não chega ao grafo (ADR 437).
    await ensure_budget(user)
    # O middleware (src/api/middleware.py) já calculou este id, ligou-o ao
    # ContextVar do logging e devolve-o no cabeçalho da resposta. Voltar a
    # calculá-lo aqui gerava um uuid DIFERENTE quando o cliente não envia
    # cabeçalho: os logs levavam um id e a base de dados outro, tornando a
    # auditoria incorrelacionável com os logs (ADR 115).
    trace_id = getattr(request.state, "request_id", None) or str(uuid.uuid4())
    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)
    config = {
        "configurable": {"thread_id": checkpoint_key(user.user_id, body.thread_id)},
        "recursion_limit": RECURSION_LIMIT,
        # ADR 415: the id Grafana lists is the one to search in LangSmith.
        "metadata": {"trace_id": trace_id},
    }
    if not await _take_thread(config, trace_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail={"code": "turn_in_progress"}
        )
    # From here the caller frees the thread when the turn ends.
    try:
        if body.resume is not None:
            await _reject_resume_without_question(graph, config)
        payload = await _payload_for(
            body, checkpointer, config, user_sub=user.user_id, trace_id=trace_id
        )
    except BaseException:
        await _free_thread(config, trace_id)
        raise
    return graph, payload, config, trace_id


@router.post("/chat", response_model=ChatResponse)
@limiter.limit(DEFAULT_RATE_LIMIT)
async def chat(
    request: Request,
    body: ChatRequest,
    user: User = Depends(get_current_user),
) -> ChatResponse:
    graph, payload, config, trace_id = await _preparar_turno(request, body, user)

    async def turno() -> ESGQueryState:
        # O gasto conta-se dentro da tarefa destacada: um cliente que desliga
        # não leva a resposta, mas a pergunta foi paga na mesma.
        try:
            return await graph.ainvoke(payload, config=config)
        finally:
            # Também quando o grafo falha, como o `run()` do stream: as idas
            # ao modelo antes da falha foram pagas (security review, 2026-12-09).
            await record_spend(user, trace_id)
            await _free_thread(config, trace_id)

    result: ESGQueryState = await _detached(turno())

    response = _response_payload(result, thread_id=body.thread_id, trace_id=trace_id)
    logger.info(
        "chat_completed",
        extra={
            "trace_id": trace_id,
            "thread_id": body.thread_id,
            "status": response.status,
        },
    )
    return response


async def _stream_turn(
    graph,
    payload: Any,
    config: dict,
    *,
    thread_id: str,
    trace_id: str,
    user: User | None = None,
) -> AsyncIterator[str]:
    """Drive the graph and emit one `progress` event per node, then exactly
    one terminal event.

    The graph runs in its own task pushing into a queue, rather than being
    iterated directly by the generator, for the same reason `_detached`
    exists: when the client goes away the generator is closed, and a graph
    iterated inside it would be cancelled mid tool-loop. Here it keeps
    running to `report` against a queue nobody is reading.
    """
    queue: asyncio.Queue = asyncio.Queue()
    final: dict[str, Any] = {}

    async def run() -> None:
        try:
            async for update in graph.astream(payload, config=config, stream_mode="updates"):
                for node, values in update.items():
                    if node == "__interrupt__":
                        final["__interrupt__"] = values
                        continue
                    final.update(values or {})
                    await queue.put(node)
        except Exception:  # noqa: BLE001 - surfaced to the client as an event
            logger.exception("chat_stream_failed", extra={"trace_id": trace_id})
            final["__error__"] = True
        finally:
            # Aqui e não depois do ciclo: se o cliente desligar, o gerador fecha
            # e o que vem a seguir ao `yield` nunca corre; esta tarefa corre.
            if user is not None:
                await record_spend(user, trace_id)
            await _free_thread(config, trace_id)
            await queue.put(None)

    task = asyncio.ensure_future(run())
    while True:
        node = await queue.get()
        if node is None:
            break
        phase = _PHASES.get(node)
        if phase:
            yield _sse("progress", {"trace_id": trace_id, "node": node, "phase": phase})

    await asyncio.shield(task)
    if final.pop("__error__", False):
        yield _sse("error", {"trace_id": trace_id, "thread_id": thread_id})
        return

    response = _response_payload(final, thread_id=thread_id, trace_id=trace_id)
    event = "clarification" if response.status == "awaiting_clarification" else "result"
    logger.info(
        "chat_completed",
        extra={"trace_id": trace_id, "thread_id": thread_id, "status": response.status},
    )
    yield _sse(event, response.model_dump())


@router.post("/chat/stream")
@limiter.limit(DEFAULT_RATE_LIMIT)
async def chat_stream(
    request: Request,
    body: ChatRequest,
    user: User = Depends(get_current_user),
) -> StreamingResponse:
    """Same contract as `/v1/chat`, delivered as SSE.

    Only progress tokens stream. The answer arrives whole, in one terminal
    event, after `verify` has released it — streaming the text itself would
    put unverified content on the user's screen (invariant #7).
    """
    graph, payload, config, trace_id = await _preparar_turno(request, body, user)

    return StreamingResponse(
        _stream_turn(
            graph, payload, config, thread_id=body.thread_id, trace_id=trace_id, user=user
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

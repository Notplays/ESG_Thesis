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
"""

import logging
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from langgraph.types import Command
from pydantic import BaseModel, Field

from src.agents.graph import RECURSION_LIMIT, build_graph
from src.api.auth import get_current_user
from src.api.rate_limit import DEFAULT_RATE_LIMIT, limiter
from src.models.db import User
from src.models.state import ESGQueryState
from src.tools.checkpointer import get_checkpointer

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1", tags=["chat"])


class ChatRequest(BaseModel):
    thread_id: str = Field(max_length=64)
    message: str | None = Field(default=None, max_length=4000)
    # The answer to a clarification this thread is waiting on. Mutually
    # exclusive with `message`: a thread cannot start a new question and
    # answer a pending one in the same request.
    resume: str | None = Field(default=None, max_length=256)
    history_window: list[dict] | None = None
    locale: str | None = Field(default=None, max_length=16)


class ChatResponse(BaseModel):
    thread_id: str
    trace_id: str
    status: str
    answer: str | None = None
    clarification: dict | None = None
    fallback_level: str | None = None
    lineage: list[dict] = Field(default_factory=list)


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
        "user_sub": user_sub,
        "locale": request.locale,
        "history_window": request.history_window,
        "rewritten": None,
        "messages": [],
        "iteration_count": 0,
        "pending_tool_call": None,
        "terminal_reason": None,
        "final_answer": None,
        "cited_values": None,
        "out_of_scope": [],
        "unsupported_parts": [],
        "unservable_requests": [],
        "suggested_follow_ups": [],
        "unmatched_mentions": [],
        "coverage_retry_done": False,
        "verification": None,
        "answer_lineage": None,
        "fallback_level": "none",
        "status": "pending",
    }


async def _thread_has_history(checkpointer, config: dict) -> bool:
    return await checkpointer.aget_tuple(config) is not None


@router.post("/chat", response_model=ChatResponse)
@limiter.limit(DEFAULT_RATE_LIMIT)
async def chat(
    request: Request,
    body: ChatRequest,
    user: User = Depends(get_current_user),
) -> ChatResponse:
    if (body.message is None) == (body.resume is None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Send exactly one of `message` (a new question) or `resume` (an answer to a "
            "pending clarification).",
        )

    trace_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)
    config = {
        "configurable": {"thread_id": body.thread_id},
        "recursion_limit": RECURSION_LIMIT,
    }

    if body.resume is not None:
        payload: Any = Command(resume=body.resume)
    else:
        turn = _new_turn_state(body, user_sub=user.user_id, trace_id=trace_id)
        if not await _thread_has_history(checkpointer, config):
            turn |= _fresh_conversation_state()
        payload = turn

    result: ESGQueryState = await graph.ainvoke(payload, config=config)

    interrupts = result.get("__interrupt__")
    if interrupts:
        # Verify-before-release (invariant #7) applies to answers, not to
        # questions: a clarification is returned as data for the client to
        # render, and the thread stays parked on the checkpoint until a
        # `resume` arrives or the TTL job reaps it.
        logger.info(
            "chat_clarification_requested",
            extra={"trace_id": trace_id, "thread_id": body.thread_id},
        )
        return ChatResponse(
            thread_id=body.thread_id,
            trace_id=trace_id,
            status="awaiting_clarification",
            clarification=interrupts[0].value,
        )

    lineage = [entry.model_dump() for entry in (result.get("answer_lineage") or [])]
    logger.info(
        "chat_completed",
        extra={
            "trace_id": trace_id,
            "thread_id": body.thread_id,
            "status": result["status"],
        },
    )
    return ChatResponse(
        thread_id=body.thread_id,
        trace_id=trace_id,
        status=result["status"],
        answer=result.get("final_answer"),
        fallback_level=result.get("fallback_level"),
        lineage=lineage,
    )

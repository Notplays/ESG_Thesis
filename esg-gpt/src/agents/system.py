"""System agent. ADR 41 (docs/decisions.md) — small talk and questions
about the system itself ("what can you help me with"), never an actual
ESG question. Terminal node from the Supervisor, same shape as
off_topic — no Query Planning/Structured Retrieval/Analysis involved.

`answer` is phrased freely by the LLM, but constrained to the fixed
system description embedded in the prompt template — no external facts,
nothing that needs verification, which is what makes a plain LLM call
(no retrieval, no tool) an acceptable design here.
"""

import logging

from src.api.db import get_session_factory
from src.models.contracts import SystemAnswer
from src.models.db import AuditLog
from src.models.state import ESGQueryState
from src.tools import llm, prompts

logger = logging.getLogger(__name__)

PROMPT_NAME = "system_answer"


async def _record_audit_event(trace_id: str, event_type: str, details: dict) -> None:
    session_factory = get_session_factory()
    async with session_factory() as session, session.begin():
        session.add(AuditLog(trace_id=trace_id, event_type=event_type, details=details))
    logger.info(event_type, extra={"trace_id": trace_id})


async def run(state: ESGQueryState) -> ESGQueryState:
    question = state["rewritten"].standalone_question

    loaded = await prompts.get_active_prompt(PROMPT_NAME)
    prompt = loaded.template.format(question=question)
    prompt_version = f"{loaded.name}:{loaded.version}"

    try:
        completion = await llm.complete(
            prompt, response_model=SystemAnswer, prompt_version=prompt_version
        )
    except TimeoutError as exc:
        # ADR 50 — small talk sem substância a inventar sem o LLM.
        logger.error("system_llm_timeout", extra={"trace_id": state["trace_id"]})
        await _record_audit_event(state["trace_id"], "llm_timeout", {"error": str(exc)})
        return {
            **state,
            "final_answer": None,
            "fallback_level": "no_answer",
            "prompt_versions": {**state["prompt_versions"], "system": prompt_version},
        }

    logger.info("system_answered", extra={"trace_id": state["trace_id"]})

    return {
        **state,
        "final_answer": completion.parsed.answer,
        "prompt_versions": {**state["prompt_versions"], "system": prompt_version},
        "token_usage": {
            **state["token_usage"],
            "system": state["token_usage"].get("system", 0)
            + completion.token_usage["total_tokens"],
        },
    }

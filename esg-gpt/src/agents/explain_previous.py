"""Explain-previous agent. ADR 41 (docs/decisions.md) — asks for the
METHOD or PROVENANCE of an answer already given earlier in this same
conversation (a formula, a data source, cache vs. fresh), never for more
interpretive depth (that stays "interpretive", handled by Context RAG —
see the Supervisor prompt's boundary rule).

Never generates new substance: `_known_facts` builds a plain string from
state DETERMINISTICALLY, before any LLM call — the LLM's only job is to
rephrase those facts naturally in the right language, never to add,
infer, or guess anything beyond them (enforced by prompt instruction,
same trust boundary as every other LLM call in this codebase, not by
schema). Reads whichever of the mutually exclusive result shapes
(state.py) is present — analysis_result (derived_analysis) or one of
raw_data/population_data/indicator_survey (lookup) — and falls back to
an honest "nothing to explain" fact otherwise (first message in the
thread, or the Supervisor guessed wrong).

Depends on the LangGraph Postgres checkpointer carrying state across
turns on the same thread_id — confirmed empirically with a minimal
no-LLM test graph (ADR 41), but not yet exercised by anything shaped
like the real per-turn invocation loop, since the API layer that would
call this turn over turn (Fase 6) doesn't exist yet.

Only ever reads raw_data[0] for lineage purposes (data_snapshot_id/
cache_hit/coverage_ratio) even when several bundles are present — ADR 39
already established country/indicator pairs in a raw_data list share a
single indicator_code, and cache/coverage tend to be the same fetch
pattern across the list; picking the first is a reasonable summary, not
a full per-bundle breakdown (out of scope for a first version).
"""

import logging

from src.api.db import get_session_factory
from src.models.contracts import ExplainPreviousAnswer
from src.models.db import AuditLog
from src.models.state import ESGQueryState
from src.tools import llm, prompts

logger = logging.getLogger(__name__)

PROMPT_NAME = "explain_previous_answer"

_NOTHING_TO_EXPLAIN = (
    "NOTHING_TO_EXPLAIN — no calculation or lookup happened earlier in this conversation"
)


def _known_facts(state: ESGQueryState) -> str:
    analysis_result = state["analysis_result"]
    if analysis_result is not None:
        return f"{analysis_result.method_description} | {analysis_result.formula_with_values}"

    raw_data = state["raw_data"]
    if raw_data is not None:
        bundle = raw_data[0]
        return (
            f"data_snapshot_id={bundle.data_snapshot_id}, cache_hit={bundle.cache_hit}, "
            f"coverage_ratio={bundle.coverage_ratio}"
        )

    population_data = state["population_data"]
    if population_data is not None:
        return (
            f"cache_hit={population_data.cache_hit}, "
            f"coverage_ratio={population_data.coverage_ratio}, year={population_data.year}"
        )

    indicator_survey = state["indicator_survey"]
    if indicator_survey is not None:
        return (
            f"cache_hit={indicator_survey.cache_hit}, "
            f"coverage_ratio={indicator_survey.coverage_ratio}"
        )

    return _NOTHING_TO_EXPLAIN


async def _record_audit_event(trace_id: str, event_type: str, details: dict) -> None:
    session_factory = get_session_factory()
    async with session_factory() as session, session.begin():
        session.add(AuditLog(trace_id=trace_id, event_type=event_type, details=details))
    logger.info(event_type, extra={"trace_id": trace_id})


async def run(state: ESGQueryState) -> ESGQueryState:
    question = state["rewritten"].standalone_question
    facts = _known_facts(state)

    loaded = await prompts.get_active_prompt(PROMPT_NAME)
    prompt = loaded.template.format(question=question, facts=facts)
    prompt_version = f"{loaded.name}:{loaded.version}"

    try:
        completion = await llm.complete(
            prompt, response_model=ExplainPreviousAnswer, prompt_version=prompt_version
        )
    except TimeoutError as exc:
        # ADR 50 — os factos já estão determinados (_known_facts), só a
        # reformulação falhou. Nada para inventar sem o LLM.
        logger.error("explain_previous_llm_timeout", extra={"trace_id": state["trace_id"]})
        await _record_audit_event(state["trace_id"], "llm_timeout", {"error": str(exc)})
        return {
            **state,
            "final_answer": None,
            "fallback_level": "no_answer",
            "prompt_versions": {**state["prompt_versions"], "explain_previous": prompt_version},
        }

    logger.info(
        "explain_previous_answered",
        extra={"trace_id": state["trace_id"], "had_facts": facts != _NOTHING_TO_EXPLAIN},
    )

    return {
        **state,
        "final_answer": completion.parsed.answer,
        "prompt_versions": {**state["prompt_versions"], "explain_previous": prompt_version},
        "token_usage": {
            **state["token_usage"],
            "explain_previous": state["token_usage"].get("explain_previous", 0)
            + completion.token_usage["total_tokens"],
        },
    }

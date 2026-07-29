"""Analysis agent. Fase 3.2 (IMPLEMENTATION_PLAN.md), proposta §5.13, §6.4.

Código pandas gerado pelo LLM → run_in_sandbox (src/tools/sandbox.py) →
auditado com trace_id (AuditLog). Falha do sandbox NUNCA propaga como
erro não tratado — fica registada em analysis_result.error e o estado é
marcado fallback_level="no_answer"; a peça que falta (Fase 3.3, item
seguinte no IMPLEMENTATION_PLAN) é o Supervisor gerar uma descrição
textual a partir desse erro em vez de simplesmente reportar "sem
resposta" — não construída aqui.

Mesma disciplina para a chamada LLM em si (geração do código, ANTES do
sandbox correr) — TimeoutError apanhado explicitamente, nunca deixado
propagar. Verificado ao vivo (Azure Foundry, pedido real a exceder os
10s de src/tools/llm.py): sem isto, o erro subia sem tratamento até
rebentar graph.ainvoke() inteiro — em produção seria um erro 500 não
tratado, não uma degradação graciosa. Usa `event_type="llm_timeout"`,
o valor da taxonomia de falhas (src/agents/CLAUDE.md) que já existia
no docstring mas nunca tinha sido emitido em lado nenhum do código.

Só um dos três bundles chega a este agente (state.py: raw_data XOR
population_data XOR indicator_survey; region_membership nunca — essa
forma só existe para indicator_scope="none", sempre classificado como
"lookup" pelo Supervisor, nunca "derived_analysis", ver graph.py). Cada
forma tem uma estrutura de dados diferente (ADR 18/20/24/28), por isso o
prompt recebe uma descrição textual da forma específica, não um schema
genérico — o LLM escreve pandas contra o JSON literal que vai receber,
não contra uma abstração.
"""

import json
import logging

from src.api.db import get_session_factory
from src.models.contracts import AnalysisResult, GeneratedAnalysisCode
from src.models.db import AuditLog
from src.models.state import ESGQueryState
from src.tools import llm, prompts, sandbox

logger = logging.getLogger(__name__)

PROMPT_NAME = "analysis_generate_code"

_RAW_DATA_SHAPE = (
    "data['bundles'] is a list of objects, one per country, each with "
    "indicator_code, country_code, values (a dict mapping year string, e.g. "
    "'2021', to a float or null), coverage_ratio, first_year, last_year. "
    "All bundles share the same indicator_code (never compare different "
    "indicators against each other)."
)
_POPULATION_DATA_SHAPE = (
    "data has indicator_code, year (int), and values (a dict mapping "
    "country_code, e.g. 'PRT', to a float or null) — one indicator, many "
    "countries, a single shared year."
)
_INDICATOR_SURVEY_SHAPE = (
    "data has country_code and values (a dict mapping indicator_code to its "
    "most recently available float value, or null if the indicator has "
    "never been observed for this country) — one country, many indicators, "
    "each at its own most recent year (years are not aligned across "
    "indicators, so no cross-indicator year comparison is possible)."
)


def _build_sandbox_input(state: ESGQueryState) -> tuple[dict, str]:
    if state["raw_data"] is not None:
        data = {"bundles": [b.model_dump() for b in state["raw_data"]]}
        return data, _RAW_DATA_SHAPE
    if state["population_data"] is not None:
        return state["population_data"].model_dump(), _POPULATION_DATA_SHAPE
    if state["indicator_survey"] is not None:
        return state["indicator_survey"].model_dump(), _INDICATOR_SURVEY_SHAPE
    raise ValueError(
        "analysis.run called with no raw_data/population_data/indicator_survey in state"
    )


async def _record_audit_event(trace_id: str, event_type: str, details: dict) -> None:
    session_factory = get_session_factory()
    async with session_factory() as session, session.begin():
        session.add(AuditLog(trace_id=trace_id, event_type=event_type, details=details))
    logger.info(event_type, extra={"trace_id": trace_id})


async def run(state: ESGQueryState) -> ESGQueryState:
    question = state["rewritten"].standalone_question
    data, data_shape = _build_sandbox_input(state)

    loaded = await prompts.get_active_prompt(PROMPT_NAME)
    prompt = loaded.template.format(
        question=question, data_shape=data_shape, data_json=json.dumps(data)
    )
    prompt_version = f"{loaded.name}:{loaded.version}"

    try:
        completion = await llm.complete(
            prompt, response_model=GeneratedAnalysisCode, prompt_version=prompt_version
        )
    except TimeoutError as exc:
        # Infrastructure failure BEFORE the sandbox even runs — different
        # failure class from sandbox_error (a real generated-code problem)
        # and, confirmed live, was previously left uncaught: it propagated
        # as an unhandled exception all the way out of graph.ainvoke(),
        # which would surface as an unhandled server error in production
        # rather than a graceful "couldn't compute this" — same graceful-
        # degradation treatment sandbox_error already gets, using the
        # `llm_timeout` failure taxonomy value (src/agents/CLAUDE.md) that
        # existed in the docstring but was never actually emitted anywhere.
        logger.error("analysis_llm_timeout", extra={"trace_id": state["trace_id"]})
        await _record_audit_event(state["trace_id"], "llm_timeout", {"error": str(exc)})
        result = AnalysisResult(code="", output=None, stdout="", error=f"llm_timeout: {exc}")
        return {
            **state,
            "analysis_result": result,
            "fallback_level": "no_answer",
            "prompt_versions": {**state["prompt_versions"], "analysis": prompt_version},
        }
    generated_code = completion.parsed.code

    result = await sandbox.run_in_sandbox(generated_code, data)
    # ADR 40 — method_description/formula/formula_with_values vêm do LLM
    # (gerados junto com o código), não do sandbox (driver genérico, sem
    # noção de "método de cálculo") — sempre preenchidos, mesmo quando a
    # execução falha depois.
    result = result.model_copy(
        update={
            "method_description": completion.parsed.method_description,
            "formula": completion.parsed.formula,
            "formula_with_values": completion.parsed.formula_with_values,
        }
    )

    updated_token_usage = {
        **state["token_usage"],
        "analysis": state["token_usage"].get("analysis", 0)
        + completion.token_usage["total_tokens"],
    }
    updated_prompt_versions = {**state["prompt_versions"], "analysis": prompt_version}

    if result.error is not None:
        logger.warning(
            "analysis_sandbox_error", extra={"trace_id": state["trace_id"], "error": result.error}
        )
        await _record_audit_event(
            state["trace_id"],
            "sandbox_error",
            {"code": result.code, "error": result.error},
        )
        return {
            **state,
            "analysis_result": result,
            "fallback_level": "no_answer",
            "prompt_versions": updated_prompt_versions,
            "token_usage": updated_token_usage,
        }

    await _record_audit_event(
        state["trace_id"],
        "analysis_completed",
        {
            "code": result.code,
            "output": result.output,
            "method_description": result.method_description,
            "formula_with_values": result.formula_with_values,
        },
    )
    return {
        **state,
        "analysis_result": result,
        "prompt_versions": updated_prompt_versions,
        "token_usage": updated_token_usage,
    }

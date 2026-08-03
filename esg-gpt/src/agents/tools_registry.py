"""Tool registry for the LLM-first tool-calling agent (src/agents/orchestrator.py).

Substitui a orquestração fixa que vivia em query_planning.py/
structured_retrieval.py/analysis.py — a LÓGICA determinística dessas
funções (a cascata híbrida de resolução, o fetch em cache de duas camadas,
a decisão graduada por coverage_ratio, a execução em sandbox) fica
inalterada, só a FORMA muda: em vez de um `run(state) -> state` fixo por
categoria de pergunta, cada capacidade vira uma ferramenta que o próprio
LLM escolhe chamar. Ver o plano em
/home/david/.claude/plans/parsed-forging-tome.md, secção "As ferramentas
concretas", para a tabela ferramenta -> função original espelhada.

Duas listas por design:
- `TOOL_SCHEMAS`: TODAS as ferramentas (incl. `ask_user_to_clarify` e
  `submit_final_answer`) — é o que se passa a `tools=` em cada chamada de
  `src/tools/llm_agent.agent_step`, para o LLM ver e escolher.
- `TOOL_DISPATCH`: só as ferramentas "normais", que o orchestrator despacha
  através do nó genérico `execute_tool`. `ask_user_to_clarify` (só pode
  chamar `interrupt()` dentro do seu próprio nó dedicado — ver docstring
  de `src/tools/llm_agent.py`, ponto sobre porque o ciclo é um grafo, não
  um loop) e `submit_final_answer` (termina o ciclo, entra em
  verify_and_report) são despachados por rota própria no orchestrator,
  NUNCA por este dicionário — por isso ficam de fora dele, apesar de
  estarem em TOOL_SCHEMAS.

Cada função de ferramenta "normal" tem a assinatura
`async def fn(arguments: dict, state: ESGQueryState) -> ToolResult` —
`arguments` são os argumentos que o LLM passou (já `json.loads`); `state` é
só para LEITURA de registos do lado do servidor (nunca escrita direta —
`ToolResult.state_updates` é o único canal, o orchestrator faz o merge).
`ToolResult.content` é exatamente o que o orchestrator grava em
`state["tool_call_results"][tool_call.id]` E o que volta ao LLM na
mensagem "tool" — o MESMO objeto nos dois sítios, de propósito: é contra
`tool_call_results` que `verifier.py` compara cada valor citado, nunca
contra o texto que o LLM escreve.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any, NamedTuple

from sqlalchemy import select

from src.agents.clarification import with_decline_option
from src.api.db import get_session_factory
from src.models.contracts import (
    ClarificationOption,
    ClarificationRequest,
    ExplainPreviousAnswer,
    GeneratedAnalysisCode,
    RawDataBundle,
    SystemAnswer,
)
from src.models.db import AuditLog, IndicatorCatalog
from src.models.state import ESGQueryState
from src.tools import embeddings, llm, prompts, qdrant, regions, resolution, sandbox, worldbank

logger = logging.getLogger(__name__)


class ToolResult(NamedTuple):
    content: dict
    state_updates: dict


ToolFn = Callable[[dict, ESGQueryState], Awaitable[ToolResult]]

TOP_K = 3
# ADR 9 (docs/decisions.md) — provisório, precisa de calibração com mais dados.
SEMANTIC_SCORE_THRESHOLD = 0.5
# ADR 43 — piso abaixo do qual uma resolução semântica fica marcada
# low_confidence, nunca recusada (ver src/agents/query_planning.py, origem
# desta lógica, para o raciocínio completo).
SEMANTIC_FLOOR_THRESHOLD = 0.55
LOW_COVERAGE_THRESHOLD = 0.5
# ADR 35 — limite de concorrência para a sondagem por-país (fetch_indicator_survey).
SURVEY_FETCH_CONCURRENCY = 20

# Revisão pós-ADR 53 (2026-08-03, docs/prioridades item 4): os 4 valores
# acima (mais SCORE_THRESHOLD/MARGIN_THRESHOLD em src/tools/resolution.py)
# são herdados sem alteração das ADRs que já os calibraram ao vivo (9, 43,
# 35) — a mudança de arquitetura só mudou QUEM chama a cascata de
# resolução (agora tools_registry.py, antes query_planning.py), nunca a
# lógica nem os valores. Confirmado ao vivo nesta ronda: ambiguidade
# genuína (CO2/GHG, poverty) continuou a disparar ask_user_to_clarify
# corretamente contra Groq e Azure Foundry, sem falso negativo observado —
# não há motivo, com a evidência disponível, para mudar nenhum destes
# números agora. Uma recalibração real (varrer valores contra um dataset
# anotado) é trabalho da Fase 7 (golden dataset), não desta ronda.


async def _record_audit_event(trace_id: str, event_type: str, details: dict) -> None:
    session_factory = get_session_factory()
    async with session_factory() as session, session.begin():
        session.add(AuditLog(trace_id=trace_id, event_type=event_type, details=details))
    logger.info(event_type, extra={"trace_id": trace_id})


# --------------------------------------------------------------------------
# Helpers de resolução (portados de src/agents/query_planning.py)
# --------------------------------------------------------------------------


def _indicator_is_confident(matches: list[resolution.ScoredMatch]) -> bool:
    if matches and matches[0].method == "semantic":
        return resolution.is_confident(matches, score_threshold=SEMANTIC_SCORE_THRESHOLD)
    return resolution.is_confident(matches)


def _is_low_confidence_semantic(matches: list[resolution.ScoredMatch]) -> bool:
    return (
        bool(matches)
        and matches[0].method == "semantic"
        and matches[0].score < SEMANTIC_FLOOR_THRESHOLD
    )


async def _semantic_fallback(
    question: str, fuzzy_matches: list[resolution.ScoredMatch], trace_id: str
) -> list[resolution.ScoredMatch]:
    if not question.strip():
        return fuzzy_matches
    try:
        query_vectors = await embeddings.embed([question])
        semantic_results = await qdrant.search_indicators(query_vectors[0], top_k=TOP_K)
    except TimeoutError as exc:
        logger.error("resolve_indicators_semantic_timeout", extra={"trace_id": trace_id})
        await _record_audit_event(trace_id, "llm_timeout", {"error": str(exc)})
        return fuzzy_matches
    if not semantic_results:
        return fuzzy_matches
    return [
        resolution.ScoredMatch(code=code, name=name, score=score, method="semantic")
        for code, name, score in semantic_results
    ]


async def _indicator_mentions(question: str, trace_id: str) -> list[list[resolution.ScoredMatch]]:
    mentions = await resolution.resolve_indicator_mentions(question, top_k=TOP_K)
    if len(mentions) == 1 and not _indicator_is_confident(mentions[0]):
        mentions = [await _semantic_fallback(question, mentions[0], trace_id)]
    return mentions


# --------------------------------------------------------------------------
# resolve_indicators_in_question / resolve_countries_in_question / list_regions
# --------------------------------------------------------------------------


async def resolve_indicators_in_question(arguments: dict, state: ESGQueryState) -> ToolResult:
    question = arguments["question"]
    mentions = await _indicator_mentions(question, state["trace_id"])

    resolved_codes = set(state.get("resolved_indicator_codes", []))
    mention_results = []
    for mention in mentions:
        confident = _indicator_is_confident(mention)
        low_confidence = (not confident) and _is_low_confidence_semantic(mention)
        candidates = [{"code": m.code, "name": m.name, "method": m.method} for m in mention]
        resolved_codes.update(m.code for m in mention)
        mention_results.append(
            {
                "confident": confident,
                "low_confidence": low_confidence,
                "candidates": candidates,
            }
        )

    return ToolResult(
        content={"mentions": mention_results},
        state_updates={"resolved_indicator_codes": sorted(resolved_codes)},
    )


async def resolve_countries_in_question(arguments: dict, state: ESGQueryState) -> ToolResult:
    question = arguments["question"]
    mentions = resolution.resolve_country_mentions(question, top_k=TOP_K)
    mention_results = [
        {
            "confident": resolution.is_confident(mention),
            "candidates": [{"code": m.code, "name": m.name, "method": m.method} for m in mention],
        }
        for mention in mentions
    ]
    return ToolResult(content={"mentions": mention_results}, state_updates={})


async def list_regions(arguments: dict, state: ESGQueryState) -> ToolResult:
    return ToolResult(
        content={
            "regions": [
                {"code": code, "name": name, "name_pt": name_pt}
                for code, name, name_pt in regions.available_regions()
            ]
        },
        state_updates={},
    )


# --------------------------------------------------------------------------
# fetch_indicator_data / fetch_population_data / fetch_indicator_survey /
# fetch_region_membership (portados de src/agents/structured_retrieval.py)
# --------------------------------------------------------------------------


def _bundle_year_warning(
    bundles: list[RawDataBundle], *, year: int | None, year_range_start: int | None,
    year_range_end: int | None,
) -> str | None:
    """ADR 45/48 — nunca substituir silenciosamente por outro ano já
    presente na série; só avisa (o agente decide o que fazer com o aviso,
    ex. admitir a lacuna na resposta final), nunca bloqueia sozinho como o
    grafo fixo antigo fazia (aqui não há "fallback_level" automático — é o
    submit_final_answer/verify_and_report que decide o que isso implica)."""
    if year is not None and any(b.values.get(str(year)) is None for b in bundles):
        return f"requested year {year} has no real data in at least one series"
    if year_range_start is not None:
        requested_years = range(year_range_start, year_range_end + 1)
        if any(all(b.values.get(str(y)) is None for y in requested_years) for b in bundles):
            return (
                f"requested range {year_range_start}-{year_range_end} has no real data "
                "at all in at least one series"
            )
    return None


async def fetch_indicator_data(arguments: dict, state: ESGQueryState) -> ToolResult:
    indicator_code = arguments["indicator_code"]
    country_codes: list[str] = arguments["country_codes"]
    year = arguments.get("year")
    year_range_start = arguments.get("year_range_start")
    year_range_end = arguments.get("year_range_end")

    resolved_codes = set(state.get("resolved_indicator_codes", []))
    if indicator_code not in resolved_codes:
        # Achado ao vivo (src/tools/llm_agent.py): o modelo inventa códigos
        # plausíveis mas errados a partir da própria memória quando tem
        # oportunidade — nunca aceitar um indicator_code que não veio de
        # uma chamada real a resolve_indicators_in_question NESTA conversa.
        return ToolResult(
            content={
                "error": "unresolved_indicator_code",
                "message": (
                    f"{indicator_code!r} was not returned by resolve_indicators_in_question "
                    "in this conversation. Call that tool first and use one of its candidate "
                    "codes verbatim — never type an indicator code from memory."
                ),
            },
            state_updates={},
        )

    try:
        bundles = [
            RawDataBundle(
                indicator_code=cached["indicator_code"],
                country_code=cached["country_code"],
                values=cached["values"],
                coverage_ratio=cached["coverage_ratio"],
                first_year=cached["first_year"],
                last_year=cached["last_year"],
                cache_hit=cached["cache_hit"],
                data_snapshot_id=cached["data_snapshot_id"],
            )
            for country_code in country_codes
            for cached in [await worldbank.get_cached_or_fetch(indicator_code, country_code)]
        ]
    except TimeoutError as exc:
        logger.error("fetch_indicator_data_api_timeout", extra={"trace_id": state["trace_id"]})
        await _record_audit_event(state["trace_id"], "api_timeout", {"error": str(exc)})
        return ToolResult(content={"error": "api_timeout", "message": str(exc)}, state_updates={})

    warning = _bundle_year_warning(
        bundles, year=year, year_range_start=year_range_start, year_range_end=year_range_end
    )
    worst = min(bundles, key=lambda b: b.coverage_ratio)
    content: dict[str, Any] = {
        "bundles": [b.model_dump() for b in bundles],
        "coverage_ratio": worst.coverage_ratio,
    }
    if warning is not None:
        content["warning"] = warning
    return ToolResult(content=content, state_updates={})


async def fetch_population_data(arguments: dict, state: ESGQueryState) -> ToolResult:
    indicator_code = arguments["indicator_code"]
    resolved_codes = set(state.get("resolved_indicator_codes", []))
    if indicator_code not in resolved_codes:
        return ToolResult(
            content={
                "error": "unresolved_indicator_code",
                "message": (
                    f"{indicator_code!r} was not returned by resolve_indicators_in_question "
                    "in this conversation. Call that tool first."
                ),
            },
            state_updates={},
        )

    region_code = arguments.get("region_code")
    exclude_country_codes = set(arguments.get("exclude_country_codes", []))
    year = arguments.get("year")
    country_codes = (
        None if region_code is None else regions.get_region_members(
            region_code, exclude=exclude_country_codes
        )
    )

    try:
        values, resolved_year, coverage_ratio, cache_hit = await worldbank.get_cached_or_fetch_bulk(
            indicator_code, country_codes, requested_year=year
        )
    except TimeoutError as exc:
        logger.error("fetch_population_data_api_timeout", extra={"trace_id": state["trace_id"]})
        await _record_audit_event(state["trace_id"], "api_timeout", {"error": str(exc)})
        return ToolResult(content={"error": "api_timeout", "message": str(exc)}, state_updates={})

    return ToolResult(
        content={
            "indicator_code": indicator_code,
            "values": values,
            "year": resolved_year,
            "coverage_ratio": coverage_ratio,
            "cache_hit": cache_hit,
        },
        state_updates={},
    )


def _latest_value(values: dict[str, float | None]) -> float | None:
    for year in sorted(values, key=int, reverse=True):
        if values[year] is not None:
            return values[year]
    return None


async def fetch_indicator_survey(arguments: dict, state: ESGQueryState) -> ToolResult:
    country_code = arguments["country_code"]
    codes = await worldbank.list_catalog_codes()
    semaphore = asyncio.Semaphore(SURVEY_FETCH_CONCURRENCY)

    async def _bounded_fetch(code: str):
        async with semaphore:
            return await worldbank.get_cached_or_fetch(code, country_code)

    try:
        cached_list = await asyncio.gather(*(_bounded_fetch(code) for code in codes))
    except TimeoutError as exc:
        logger.error("fetch_indicator_survey_api_timeout", extra={"trace_id": state["trace_id"]})
        await _record_audit_event(state["trace_id"], "api_timeout", {"error": str(exc)})
        return ToolResult(content={"error": "api_timeout", "message": str(exc)}, state_updates={})

    values = {cached["indicator_code"]: _latest_value(cached["values"]) for cached in cached_list}
    non_null = sum(1 for v in values.values() if v is not None)
    coverage_ratio = (non_null / len(values)) if values else 0.0
    all_cache_hit = all(cached["cache_hit"] for cached in cached_list)

    return ToolResult(
        content={
            "country_code": country_code,
            "values": values,
            "coverage_ratio": coverage_ratio,
            "cache_hit": all_cache_hit,
        },
        state_updates={},
    )


async def fetch_region_membership(arguments: dict, state: ESGQueryState) -> ToolResult:
    region_code = arguments["region_code"]
    if not regions.is_valid_region_code(region_code):
        return ToolResult(
            content={
                "error": "invalid_region_code",
                "message": f"{region_code!r} is not a known region — call list_regions first.",
                "available_regions": [code for code, _, _ in regions.available_regions()],
            },
            state_updates={},
        )
    excluded = set(arguments.get("exclude_country_codes", []))
    member_codes = regions.get_region_members(region_code, exclude=excluded)
    names = resolution.country_names(member_codes)
    return ToolResult(
        content={
            "region_code": region_code,
            "members": {code: names.get(code, code) for code in member_codes},
            "count": len(member_codes),
        },
        state_updates={},
    )


# --------------------------------------------------------------------------
# explain_indicator — expõe os metadados ricos já ingeridos em
# indicator_catalog (ADR 27/30) que nenhuma ferramenta expunha até agora.
# Lacuna real identificada na validação pós-ADR 53 (docs/decisions.md): os
# dados já existiam na tabela, só não havia caminho nenhum para o agente
# responder "o que é que este indicador mede/como é calculado" — ao
# contrário de fetch_indicator_data (valores), isto nunca toca a API do
# World Bank, é sempre um SELECT direto.
# --------------------------------------------------------------------------


async def explain_indicator(arguments: dict, state: ESGQueryState) -> ToolResult:
    indicator_code = arguments["indicator_code"]
    resolved_codes = set(state.get("resolved_indicator_codes", []))
    if indicator_code not in resolved_codes:
        return ToolResult(
            content={
                "error": "unresolved_indicator_code",
                "message": (
                    f"{indicator_code!r} was not returned by resolve_indicators_in_question "
                    "in this conversation. Call that tool first."
                ),
            },
            state_updates={},
        )

    session_factory = get_session_factory()
    async with session_factory() as session:
        row = await session.scalar(
            select(IndicatorCatalog).where(IndicatorCatalog.indicator_code == indicator_code)
        )

    if row is None:
        return ToolResult(
            content={
                "error": "indicator_not_in_catalog",
                "message": f"{indicator_code!r} has no catalog entry.",
            },
            state_updates={},
        )

    return ToolResult(
        content={
            "indicator_code": row.indicator_code,
            "name": row.name,
            "unit": row.unit,
            "source_note": row.source_note,
            "source_organization": row.source_organization,
            "topics": row.topics,
            "long_definition": row.long_definition,
            "periodicity": row.periodicity,
            "aggregation_method": row.aggregation_method,
            "development_relevance": row.development_relevance,
            "limitations_and_exceptions": row.limitations_and_exceptions,
            "statistical_methodology": row.statistical_methodology,
            "other_notes": row.other_notes,
        },
        state_updates={},
    )


# --------------------------------------------------------------------------
# run_analysis (portado de src/agents/analysis.py) — nunca recebe `data`
# como argumento, lê o bundle já obtido do registo do lado do servidor por
# tool_call_id, para nunca pedir ao LLM para retranscrever números.
# --------------------------------------------------------------------------

ANALYSIS_PROMPT_NAME = "analysis_generate_code"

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


def _sourced_data_shape(source_result: dict) -> tuple[dict, str]:
    """Identifica qual das três formas de dado um resultado de ferramenta
    anterior contém, pela sua própria forma (nunca por um campo `type`
    explícito — os quatro fetch_* devolvem shapes distintas o suficiente)."""
    if "bundles" in source_result:
        return source_result, _RAW_DATA_SHAPE
    if "indicator_code" in source_result and "year" in source_result:
        return source_result, _POPULATION_DATA_SHAPE
    if "country_code" in source_result and "values" in source_result:
        return source_result, _INDICATOR_SURVEY_SHAPE
    raise ValueError("source_tool_call_id does not point at a recognized data-fetch result")


async def run_analysis(arguments: dict, state: ESGQueryState) -> ToolResult:
    question = arguments["question"]
    source_tool_call_id = arguments["source_tool_call_id"]

    source_result = state["tool_call_results"].get(source_tool_call_id)
    if source_result is None or "error" in source_result:
        return ToolResult(
            content={
                "error": "unknown_source_tool_call_id",
                "message": (
                    f"{source_tool_call_id!r} is not a prior successful fetch_* result in this "
                    "conversation — call one of the fetch_* tools first."
                ),
            },
            state_updates={},
        )
    data, data_shape = _sourced_data_shape(source_result)

    loaded = await prompts.get_active_prompt(ANALYSIS_PROMPT_NAME)
    prompt = loaded.template.format(question=question, data_shape=data_shape, data_json=str(data))
    prompt_version = f"{loaded.name}:{loaded.version}"

    try:
        completion = await llm.complete(
            prompt, response_model=GeneratedAnalysisCode, prompt_version=prompt_version
        )
    except TimeoutError as exc:
        logger.error("run_analysis_llm_timeout", extra={"trace_id": state["trace_id"]})
        await _record_audit_event(state["trace_id"], "llm_timeout", {"error": str(exc)})
        return ToolResult(
            content={"error": "llm_timeout", "message": str(exc)},
            state_updates={
                "prompt_versions": {**state["prompt_versions"], "run_analysis": prompt_version}
            },
        )

    result = await sandbox.run_in_sandbox(completion.parsed.code, data)
    result = result.model_copy(
        update={
            "method_description": completion.parsed.method_description,
            "formula": completion.parsed.formula,
            "formula_with_values": completion.parsed.formula_with_values,
        }
    )

    state_updates = {
        "prompt_versions": {**state["prompt_versions"], "run_analysis": prompt_version},
        "token_usage": {
            **state["token_usage"],
            "run_analysis": state["token_usage"].get("run_analysis", 0)
            + completion.token_usage["total_tokens"],
        },
    }

    if result.error is not None:
        logger.warning(
            "run_analysis_sandbox_error",
            extra={"trace_id": state["trace_id"], "error": result.error},
        )
        await _record_audit_event(
            state["trace_id"], "sandbox_error", {"code": result.code, "error": result.error}
        )
    else:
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

    return ToolResult(content=result.model_dump(), state_updates=state_updates)


# --------------------------------------------------------------------------
# answer_system_question / explain_previous_answer (ADR 41) — pequenas
# ferramentas de conversação, sem dados a verificar; ambas reaproveitam
# os prompts já existentes (system_answer/explain_previous_answer).
# --------------------------------------------------------------------------

SYSTEM_PROMPT_NAME = "system_answer"
EXPLAIN_PREVIOUS_PROMPT_NAME = "explain_previous_answer"
_NOTHING_TO_EXPLAIN = (
    "NOTHING_TO_EXPLAIN — no calculation or lookup happened earlier in this conversation"
)


async def answer_system_question(arguments: dict, state: ESGQueryState) -> ToolResult:
    question = arguments["question"]
    loaded = await prompts.get_active_prompt(SYSTEM_PROMPT_NAME)
    prompt = loaded.template.format(question=question)
    prompt_version = f"{loaded.name}:{loaded.version}"

    try:
        completion = await llm.complete(
            prompt, response_model=SystemAnswer, prompt_version=prompt_version
        )
    except TimeoutError as exc:
        logger.error("answer_system_question_llm_timeout", extra={"trace_id": state["trace_id"]})
        await _record_audit_event(state["trace_id"], "llm_timeout", {"error": str(exc)})
        return ToolResult(content={"error": "llm_timeout", "message": str(exc)}, state_updates={})

    updated_prompt_versions = {
        **state["prompt_versions"],
        "answer_system_question": prompt_version,
    }
    return ToolResult(
        content={"answer": completion.parsed.answer},
        state_updates={
            "prompt_versions": updated_prompt_versions,
            "token_usage": {
                **state["token_usage"],
                "answer_system_question": state["token_usage"].get("answer_system_question", 0)
                + completion.token_usage["total_tokens"],
            },
        },
    )


def _known_facts(state: ESGQueryState) -> str:
    """Varre tool_call_results (persiste entre turnos do mesmo thread_id,
    ao contrário de `messages`) do mais recente para o mais antigo, e
    devolve os factos determinísticos do primeiro fetch_*/run_analysis
    reconhecível — mesma heurística de forma usada por _sourced_data_shape."""
    for result in reversed(list(state["tool_call_results"].values())):
        if "formula_with_values" in result:
            return f"{result['method_description']} | {result['formula_with_values']}"
        if "bundles" in result and result["bundles"]:
            bundle = result["bundles"][0]
            return (
                f"data_snapshot_id={bundle['data_snapshot_id']}, cache_hit={bundle['cache_hit']}, "
                f"coverage_ratio={bundle['coverage_ratio']}"
            )
        if "indicator_code" in result and "year" in result:
            return (
                f"cache_hit={result['cache_hit']}, coverage_ratio={result['coverage_ratio']}, "
                f"year={result['year']}"
            )
        if "country_code" in result and "values" in result and "coverage_ratio" in result:
            return f"cache_hit={result['cache_hit']}, coverage_ratio={result['coverage_ratio']}"
    return _NOTHING_TO_EXPLAIN


async def explain_previous_answer(arguments: dict, state: ESGQueryState) -> ToolResult:
    question = arguments["question"]
    facts = _known_facts(state)

    loaded = await prompts.get_active_prompt(EXPLAIN_PREVIOUS_PROMPT_NAME)
    prompt = loaded.template.format(question=question, facts=facts)
    prompt_version = f"{loaded.name}:{loaded.version}"

    try:
        completion = await llm.complete(
            prompt, response_model=ExplainPreviousAnswer, prompt_version=prompt_version
        )
    except TimeoutError as exc:
        logger.error("explain_previous_answer_llm_timeout", extra={"trace_id": state["trace_id"]})
        await _record_audit_event(state["trace_id"], "llm_timeout", {"error": str(exc)})
        return ToolResult(content={"error": "llm_timeout", "message": str(exc)}, state_updates={})

    updated_prompt_versions = {
        **state["prompt_versions"],
        "explain_previous_answer": prompt_version,
    }
    return ToolResult(
        content={"answer": completion.parsed.answer, "had_facts": facts != _NOTHING_TO_EXPLAIN},
        state_updates={
            "prompt_versions": updated_prompt_versions,
            "token_usage": {
                **state["token_usage"],
                "explain_previous_answer": state["token_usage"].get("explain_previous_answer", 0)
                + completion.token_usage["total_tokens"],
            },
        },
    )


# --------------------------------------------------------------------------
# ask_user_to_clarify — SÓ o schema e um construtor puro de
# ClarificationRequest vivem aqui; o interrupt() em si só pode acontecer
# dentro do nó dedicado do orchestrator (ver docstring do módulo).
# --------------------------------------------------------------------------


def build_clarification_request(arguments: dict, trace_id: str) -> ClarificationRequest:
    options = with_decline_option(
        [
            ClarificationOption(
                value=opt["value"], label=opt["label"], description=opt.get("description")
            )
            for opt in arguments["options"]
        ]
    )
    return ClarificationRequest(
        type=arguments["clarification_type"], options=options, trace_id=trace_id
    )


# --------------------------------------------------------------------------
# Schemas (tools= do agent_step) + dispatch
# --------------------------------------------------------------------------

TOOL_SCHEMAS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "resolve_indicators_in_question",
            "description": (
                "Resolve one or more ESG indicator mentions in free text against the real "
                "indicator catalog. Always call this before fetch_indicator_data/"
                "fetch_population_data — never type an indicator_code from memory."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {
                        "type": "string",
                        "description": "The phrase or question naming the indicator(s).",
                    }
                },
                "required": ["question"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "resolve_countries_in_question",
            "description": "Resolve one or more country mentions in free text against ISO3 codes.",
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {
                        "type": "string",
                        "description": "The phrase or question naming the country/countries.",
                    }
                },
                "required": ["question"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_regions",
            "description": (
                "List the known political/geographic country groups (e.g. EU, "
                "high-income)."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_indicator_data",
            "description": (
                "Fetch a single indicator's yearly time series for one or more countries. "
                "indicator_code MUST be a code previously returned by "
                "resolve_indicators_in_question in this conversation."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "indicator_code": {"type": "string"},
                    "country_codes": {"type": "array", "items": {"type": "string"}},
                    "year": {
                        "type": ["integer", "null"],
                        "description": "A single explicit year named in the question, if any.",
                    },
                    "year_range_start": {"type": ["integer", "null"]},
                    "year_range_end": {"type": ["integer", "null"]},
                },
                "required": ["indicator_code", "country_codes"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_population_data",
            "description": (
                "Fetch one indicator's value across MANY countries for a single shared year "
                "(e.g. 'which country has the highest X', 'EU average excluding Spain'). "
                "Pass region_code=null and no exclusions for ALL countries."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "indicator_code": {"type": "string"},
                    "region_code": {"type": ["string", "null"]},
                    "exclude_country_codes": {"type": "array", "items": {"type": "string"}},
                    "year": {"type": ["integer", "null"]},
                },
                "required": ["indicator_code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_indicator_survey",
            "description": (
                "Fetch every catalog indicator's most recent value for ONE country "
                "(e.g. 'how many indicators are available for Brazil')."
            ),
            "parameters": {
                "type": "object",
                "properties": {"country_code": {"type": "string"}},
                "required": ["country_code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_region_membership",
            "description": (
                "List which countries belong to a named region/group (e.g. 'which countries "
                "are in the EU') — never involves any indicator."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "region_code": {"type": "string"},
                    "exclude_country_codes": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["region_code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "explain_indicator",
            "description": (
                "Explain what an indicator measures and how it is calculated — definition, "
                "methodology, periodicity, aggregation method, known limitations. Use this for "
                "questions about what an indicator MEANS or HOW it is computed, never for its "
                "numeric values (use fetch_indicator_data for that). indicator_code MUST be a "
                "code previously returned by resolve_indicators_in_question in this conversation."
            ),
            "parameters": {
                "type": "object",
                "properties": {"indicator_code": {"type": "string"}},
                "required": ["indicator_code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_analysis",
            "description": (
                "Run a derived calculation (growth rate, ranking, comparison, ...) over data "
                "already fetched this conversation. Never pass raw numbers as arguments — "
                "point at the fetch_* tool_call_id that already retrieved the data."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "source_tool_call_id": {
                        "type": "string",
                        "description": (
                            "The id of a prior fetch_* tool call whose result to analyze."
                        ),
                    },
                },
                "required": ["question", "source_tool_call_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "answer_system_question",
            "description": (
                "Answer small talk or questions about what this system can do — "
                "never ESG data."
            ),
            "parameters": {
                "type": "object",
                "properties": {"question": {"type": "string"}},
                "required": ["question"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "explain_previous_answer",
            "description": (
                "Explain the METHOD or PROVENANCE (formula, data source, cache) of an answer "
                "already given earlier in this same conversation — never for more interpretive "
                "depth on the topic itself."
            ),
            "parameters": {
                "type": "object",
                "properties": {"question": {"type": "string"}},
                "required": ["question"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ask_user_to_clarify",
            "description": (
                "Ask the user to choose among concrete options when a resolution is ambiguous "
                "or coverage is too low to answer confidently. Options must come verbatim from "
                "a previous tool result — never invent candidates."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "clarification_type": {
                        "type": "string",
                        "enum": [
                            "indicator_ambiguous",
                            "country_ambiguous",
                            "topic_broad",
                            "low_coverage",
                            "incompatible",
                        ],
                    },
                    "options": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "value": {"type": "string"},
                                "label": {"type": "string"},
                                "description": {"type": ["string", "null"]},
                            },
                            "required": ["value", "label"],
                        },
                    },
                },
                "required": ["clarification_type", "options"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "submit_final_answer",
            "description": (
                "Submit the final answer to the user. Ends the conversation loop. cited_values "
                "may be empty when the honest answer is that no tool covers this question."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "answer_text": {"type": "string"},
                    "cited_values": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "value": {"type": "number"},
                                "source_tool_call_id": {"type": "string"},
                            },
                            "required": ["value", "source_tool_call_id"],
                        },
                    },
                },
                "required": ["answer_text", "cited_values"],
            },
        },
    },
]

# ask_user_to_clarify e submit_final_answer NUNCA entram aqui — despacho
# próprio no orchestrator (ver docstring do módulo).
TOOL_DISPATCH: dict[str, ToolFn] = {
    "resolve_indicators_in_question": resolve_indicators_in_question,
    "resolve_countries_in_question": resolve_countries_in_question,
    "list_regions": list_regions,
    "fetch_indicator_data": fetch_indicator_data,
    "fetch_population_data": fetch_population_data,
    "fetch_indicator_survey": fetch_indicator_survey,
    "fetch_region_membership": fetch_region_membership,
    "explain_indicator": explain_indicator,
    "run_analysis": run_analysis,
    "answer_system_question": answer_system_question,
    "explain_previous_answer": explain_previous_answer,
}

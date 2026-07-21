"""Query Planning. Fase 2.5-2.7 (IMPLEMENTATION_PLAN.md), proposta §5.16, §6.2.

Cascata híbrida de resolução: exact/fuzzy (src/tools/resolution.py) →
semântico (Qdrant indicator_metadata, só para indicador — país fica
exact/fuzzy, ver src/tools/resolution.py) → resolve (score/margem) ou
clarifica com top-3 concretos via interrupt() + checkpointer Postgres.
check_compatibility é um passthrough (ADR 6, docs/decisions.md — scan
Tipo A não encontrou incompatibilidade real ainda; sempre compatible=True
até essa decisão ser reaberta).

Threshold de score é DIFERENTE por camada (ADR 9, docs/decisions.md):
0.85 para exact/fuzzy (similaridade de string), 0.5 para semântico
(similaridade cosseno, escala diferente — verificado ao vivo que 0.85
nunca é atingido por scores semânticos mesmo em matches claramente
certos). Margem (0.10) é a mesma nas duas. Ambos os valores são
provisórios — ADR 9 pede testes mais sérios antes de finalizar.

DOIS nós, mesmo motivo que src/agents/contextualizer.py: `run` faz a
resolução (inclui, no pior caso, uma chamada real a embeddings — Azure
Foundry); `clarify` faz o(s) interrupt(). Reexecutar `run` a cada retoma
repetiria essa chamada; reexecutar código dentro de `clarify` é seguro
DESDE QUE seja barato e determinístico (fuzzy/exact, não semântico) —
verificado ao vivo para o mecanismo genérico em
tests/integration/test_checkpointer.py.

Caso raro mas suportado: indicador E país ambíguos ao mesmo tempo. Nesse
caso `clarify` encadeia um SEGUNDO interrupt() dentro da mesma execução
(seguro — só há trabalho barato/determinístico entre os dois: fuzzy do
outro recurso). A única exceção aceite: se o indicador só resolveu via
semântico E o país também estava ambíguo, `clarify` volta a chamar a
cascata completa do indicador (incl. semântico) para recuperar o código
confirmado — repete uma chamada de embeddings (não uma chamada LLM), o
que é seguro e determinístico, ao contrário do caso do Contextualizador.
"""

import logging

from langgraph.types import interrupt

from src.agents.clarification import (
    record_clarification_chosen,
    record_clarification_offered,
    validate_resumed_choice,
)
from src.models.contracts import (
    ClarificationOption,
    ClarificationRequest,
    CompatibilityCheck,
    QueryPlan,
)
from src.models.state import ESGQueryState
from src.tools import qdrant, resolution
from src.tools.embeddings import embed

logger = logging.getLogger(__name__)

TOP_K = 3

# ADR 9 (docs/decisions.md) — provisório, precisa de calibração com mais dados.
SEMANTIC_SCORE_THRESHOLD = 0.5


def _indicator_is_confident(matches: list[resolution.ScoredMatch]) -> bool:
    if matches and matches[0].method == "semantic":
        return resolution.is_confident(matches, score_threshold=SEMANTIC_SCORE_THRESHOLD)
    return resolution.is_confident(matches)


async def _resolve_indicator_with_semantic_fallback(
    question: str,
) -> list[resolution.ScoredMatch]:
    matches = await resolution.resolve_indicator(question, top_k=TOP_K)
    if resolution.is_confident(matches):
        return matches

    if not question.strip():
        # Regressão (teste manual, ADR 10): a API de embeddings da Azure
        # Foundry rejeita string vazia com 400 Bad Request — nada para
        # embutir mesmo, não vale a pena tentar. Fica só com o fuzzy (já
        # não confiante), que leva a clarification normalmente.
        return matches

    query_vectors = await embed([question])
    semantic_results = await qdrant.search_indicators(query_vectors[0], top_k=TOP_K)
    if not semantic_results:
        return matches
    return [
        resolution.ScoredMatch(code=code, name=name, score=score, method="semantic")
        for code, name, score in semantic_results
    ]


def _clarification_for(
    kind: str, matches: list[resolution.ScoredMatch], trace_id: str
) -> ClarificationRequest:
    return ClarificationRequest(
        type=kind,
        options=[ClarificationOption(value=m.code, label=f"{m.name} ({m.code})") for m in matches],
        trace_id=trace_id,
    )


def _margin(matches: list[resolution.ScoredMatch]) -> float:
    return matches[0].score - matches[1].score if len(matches) > 1 else 1.0


def _plan_from(
    indicator: resolution.ScoredMatch,
    indicator_matches: list[resolution.ScoredMatch],
    country: resolution.ScoredMatch,
) -> QueryPlan:
    return QueryPlan(
        indicator_code=indicator.code,
        country_code=country.code,
        resolution_method=indicator.method,
        score=indicator.score,
        margin=_margin(indicator_matches),
    )


async def run(state: ESGQueryState) -> ESGQueryState:
    question = state["rewritten"].standalone_question

    indicator_matches = await _resolve_indicator_with_semantic_fallback(question)
    if not _indicator_is_confident(indicator_matches):
        clarification = _clarification_for(
            "indicator_ambiguous", indicator_matches, state["trace_id"]
        )
        return {**state, "clarification": clarification, "awaiting_clarification": True}

    country_matches = resolution.resolve_country(question, top_k=TOP_K)
    if not resolution.is_confident(country_matches):
        clarification = _clarification_for("country_ambiguous", country_matches, state["trace_id"])
        return {**state, "clarification": clarification, "awaiting_clarification": True}

    plan = _plan_from(indicator_matches[0], indicator_matches, country_matches[0])
    return {
        **state,
        "query_plan": plan,
        "compatibility_check": CompatibilityCheck(compatible=True),
        "clarification": None,
        "awaiting_clarification": False,
    }


async def _ask_and_resolve(
    clarification: ClarificationRequest, trace_id: str, thread_id: str
) -> resolution.ScoredMatch:
    await record_clarification_offered(trace_id, thread_id, clarification)
    resumed_value = interrupt(clarification.model_dump())
    if not validate_resumed_choice(clarification, resumed_value):
        raise ValueError(f"Resumed value {resumed_value!r} not among offered options")
    await record_clarification_chosen(trace_id, thread_id, resumed_value)

    chosen = next(opt for opt in clarification.options if opt.value == resumed_value)
    method = "semantic" if clarification.type == "indicator_ambiguous" else "fuzzy"
    return resolution.ScoredMatch(code=chosen.value, name=chosen.label, score=1.0, method=method)


async def clarify(state: ESGQueryState) -> ESGQueryState:
    """Só alcançado (edge condicional em graph.py) quando run() deixou
    awaiting_clarification=True."""
    clarification = state["clarification"]
    if clarification is None:
        raise ValueError("clarify called before run() populated state['clarification']")

    question = state["rewritten"].standalone_question
    trace_id, thread_id = state["trace_id"], state["thread_id"]

    if clarification.type == "indicator_ambiguous":
        indicator = await _ask_and_resolve(clarification, trace_id, thread_id)

        country_matches = resolution.resolve_country(question, top_k=TOP_K)
        if resolution.is_confident(country_matches):
            country = country_matches[0]
        else:
            country_clarification = _clarification_for(
                "country_ambiguous", country_matches, trace_id
            )
            country = await _ask_and_resolve(country_clarification, trace_id, thread_id)

        plan = QueryPlan(
            indicator_code=indicator.code,
            country_code=country.code,
            resolution_method="semantic",
            score=1.0,
            margin=1.0,
        )
    else:  # country_ambiguous
        country = await _ask_and_resolve(clarification, trace_id, thread_id)

        # barato e determinístico se resolver por exact/fuzzy; se precisar
        # de semântico, repete uma chamada de embeddings (não LLM) — seguro.
        indicator_matches = await _resolve_indicator_with_semantic_fallback(question)
        indicator = indicator_matches[0]

        plan = QueryPlan(
            indicator_code=indicator.code,
            country_code=country.code,
            resolution_method=indicator.method,
            score=indicator.score,
            margin=_margin(indicator_matches),
        )

    return {
        **state,
        "query_plan": plan,
        "compatibility_check": CompatibilityCheck(compatible=True),
        "clarification": None,
        "awaiting_clarification": False,
    }

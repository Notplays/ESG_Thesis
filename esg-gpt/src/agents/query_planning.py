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
(similaridade cosseno, escala diferente). Margem (0.10) é a mesma nas
duas. Ambos os valores são provisórios.

ADR 12 (docs/decisions.md) — mudança de âmbito: uma pergunta pode referir
MÚLTIPLAS entidades (ex. "compara o Brasil e a Índia"), não só uma. Cada
recurso (indicador/país) é resolvido em MENÇÕES (src/tools/resolution.py:
resolve_*_mentions) — uma pergunta comum tem uma única menção implícita
(comportamento inalterado); uma pergunta com nomes explícitos e distintos
tem várias, cada uma resolvida independentemente. QueryPlan.indicators/
.countries são por isso listas de ResolvedEntity, não campos singulares.

DOIS nós, mesmo motivo que src/agents/contextualizer.py: `run` faz a
resolução (inclui, no pior caso, uma chamada real a embeddings — Azure
Foundry, só quando há uma ÚNICA menção implícita de indicador sem
resolução literal); `clarify` faz o(s) interrupt(). `clarify` recalcula
TODAS as menções do zero em cada execução (incl. retomas) — seguro
mesmo que, no pior caso, repita uma chamada de embeddings (não LLM,
determinística, sem custo por re-chamada relevante), ao contrário do
Contextualizador, onde repetir a chamada LLM seria um problema real de
custo/não-determinismo. Qualquer número de menções ambíguas (indicador
e/ou país, uma ou várias de cada) é resolvido por interrupts sequenciais
dentro da mesma execução de `clarify` — seguro porque o LangGraph faz
replay do resume já dado a cada índice de chamada, sem repetir a
interação com o utilizador.

ADR 28 (docs/decisions.md) — indicator_scope="all" (direção inversa do
ADR 24, ADR 18 ponto 2b): salta a resolução de indicador inteiramente
(nunca há menção nenhuma a resolver) — só a dimensão país continua a
passar pela cascata normal. A combinação indicator_scope="all" com
country_scope!="named" é travada mais cedo, em graph.py, antes deste
agente sequer correr — o model_validator de QueryPlan continua a
rejeitá-la como defesa em profundidade, mas nunca deveria chegar aqui.

ADR 29 (docs/decisions.md) — region_code inválido (o Supervisor devolve
um código fora da lista real, nunca observado ao vivo mas sem garantia
estrutural) nunca chega a regions.get_region_members (que faria KeyError
não tratado) — run() valida com regions.is_valid_region_code ANTES de
mais nada e trata como clarificação (reaproveita o tipo
"country_ambiguous", oferecendo a lista real de regiões); clarify()
resolve com o seu próprio interrupt() dedicado (_ask_for_region), mesmo
padrão dos outros dois nós.

ADR 36 (docs/decisions.md) — indicator_scope="none" ("que países há na
UE") reaproveita o MESMO gate `if indicator_scope == "named"` já usado
para "all" — nenhum código novo aqui, a resolução de indicador já ficava
vazia para qualquer valor != "named". Structured Retrieval é que decide,
a partir do QueryPlan, se produz um IndicatorSurveyBundle ("all") ou um
RegionMembershipBundle ("none") — a distinção nunca precisou de chegar a
Query Planning.
"""

import logging

from langgraph.types import interrupt

from src.agents.clarification import (
    NONE_OF_THESE_VALUE,
    ClarificationDeclined,
    record_clarification_chosen,
    record_clarification_offered,
    validate_resumed_choice,
    with_decline_option,
)
from src.api.db import get_session_factory
from src.models.contracts import (
    ClarificationOption,
    ClarificationRequest,
    CompatibilityCheck,
    QueryPlan,
    ResolvedEntity,
)
from src.models.db import AuditLog
from src.models.state import ESGQueryState
from src.tools import embeddings, qdrant, regions, resolution

logger = logging.getLogger(__name__)


async def _record_audit_event(trace_id: str, event_type: str, details: dict) -> None:
    session_factory = get_session_factory()
    async with session_factory() as session, session.begin():
        session.add(AuditLog(trace_id=trace_id, event_type=event_type, details=details))
    logger.info(event_type, extra={"trace_id": trace_id})


TOP_K = 3

# ADR 9 (docs/decisions.md) — provisório, precisa de calibração com mais dados.
SEMANTIC_SCORE_THRESHOLD = 0.5

# ADR 43 (docs/decisions.md) — piso ABAIXO do SEMANTIC_SCORE_THRESHOLD, só
# para marcar a clarificação como low_confidence, NUNCA para recusar
# oferecer as opções (tentado e revertido ao vivo: uma frase code-switched
# sobre "GDP growth" — indicador REAL — pontuava só 0.478, quase
# indistinguível dos 0.472 de "Show me the GDP per capita for Portugal" —
# indicador que genuinamente não existe. Nenhum piso escalar separa os
# dois com segurança; recusar por baixo do piso teria recusado um
# indicador real. Em vez disso, "claims fracas são sinalizadas, nunca
# bloqueadas" — CLAUDE.md — aplicado aqui: continua a oferecer, só avisa).
SEMANTIC_FLOOR_THRESHOLD = 0.55


def _indicator_is_confident(matches: list[resolution.ScoredMatch]) -> bool:
    if matches and matches[0].method == "semantic":
        return resolution.is_confident(matches, score_threshold=SEMANTIC_SCORE_THRESHOLD)
    return resolution.is_confident(matches)


def _is_low_confidence_semantic(matches: list[resolution.ScoredMatch]) -> bool:
    """ADR 43 — só chamada quando já se sabe que a menção NÃO é confiante
    (_indicator_is_confident já devolveu False). True quando o candidato
    top-1 é semântico e fica abaixo de SEMANTIC_FLOOR_THRESHOLD — as
    opções continuam a ser oferecidas, isto só decide o valor de
    ClarificationRequest.low_confidence. Nunca se aplica a fuzzy — esse
    problema é a Correção 1 (_missing_topic_word em resolution.py), um
    mecanismo diferente."""
    return (
        bool(matches)
        and matches[0].method == "semantic"
        and matches[0].score < SEMANTIC_FLOOR_THRESHOLD
    )


async def _semantic_fallback(
    question: str, fuzzy_matches: list[resolution.ScoredMatch], trace_id: str
) -> list[resolution.ScoredMatch]:
    if not question.strip():
        # Regressão (teste manual, ADR 10): a API de embeddings da Azure
        # Foundry rejeita string vazia com 400 Bad Request — nada para
        # embutir mesmo, não vale a pena tentar.
        return fuzzy_matches

    try:
        query_vectors = await embeddings.embed([question])
        semantic_results = await qdrant.search_indicators(query_vectors[0], top_k=TOP_K)
    except TimeoutError as exc:
        # ADR 50 — mesma saída de escape já usada para pergunta vazia:
        # semântico indisponível, fica só com o que o fuzzy já deu.
        logger.error("query_planning_semantic_timeout", extra={"trace_id": trace_id})
        await _record_audit_event(trace_id, "llm_timeout", {"error": str(exc)})
        return fuzzy_matches
    if not semantic_results:
        return fuzzy_matches
    return [
        resolution.ScoredMatch(code=code, name=name, score=score, method="semantic")
        for code, name, score in semantic_results
    ]


async def _indicator_mentions(question: str, trace_id: str) -> list[list[resolution.ScoredMatch]]:
    """ADR 12 — uma ou mais menções de indicador na pergunta. O fallback
    semântico só se aplica quando há uma ÚNICA menção implícita (sem
    resolução literal) e ela não é confiante por exact/fuzzy — com
    múltiplas menções literais (ex. dois códigos exatos), não faz
    sentido nem é preciso tentar semântico."""
    mentions = await resolution.resolve_indicator_mentions(question, top_k=TOP_K)
    if len(mentions) == 1 and not _indicator_is_confident(mentions[0]):
        mentions = [await _semantic_fallback(question, mentions[0], trace_id)]
    return mentions


async def _clarification_for(
    kind: str, matches: list[resolution.ScoredMatch], trace_id: str
) -> ClarificationRequest:
    """ADR 32 (docs/decisions.md): descrições só pedidas para
    indicator_ambiguous (country_ambiguous não tem fonte equivalente) — e
    só quando esta função é mesmo chamada, i.e. só quando há ambiguidade
    real a mostrar, nunca no caminho confiante (a maioria dos casos)."""
    descriptions: dict[str, str | None] = {}
    if kind == "indicator_ambiguous":
        descriptions = await resolution.short_descriptions_for([m.code for m in matches])
    options = with_decline_option(
        [
            ClarificationOption(
                value=m.code, label=f"{m.name} ({m.code})", description=descriptions.get(m.code)
            )
            for m in matches
        ]
    )
    return ClarificationRequest(
        type=kind,
        options=options,
        trace_id=trace_id,
        low_confidence=kind == "indicator_ambiguous" and _is_low_confidence_semantic(matches),
    )


def _region_code_clarification(trace_id: str) -> ClarificationRequest:
    """Defesa em profundidade (ver src/tools/regions.py:is_valid_region_code)
    — só alcançado se o Supervisor (LLM) alguma vez devolver um
    region_code fora da lista que lhe foi injetada no prompt, apesar da
    instrução explícita para nunca inventar um código. Nunca observado ao
    vivo; o tipo "country_ambiguous" é reaproveitado por ser o mais
    próximo semanticamente (ambiguidade sobre que grupo de países), sem
    justificar um novo tipo em ClarificationRequest para um caso que
    nunca disparou."""
    options = with_decline_option(
        [
            ClarificationOption(value=code, label=f"{name} ({name_pt})")
            for code, name, name_pt in regions.available_regions()
        ]
    )
    return ClarificationRequest(type="country_ambiguous", options=options, trace_id=trace_id)


def _margin(matches: list[resolution.ScoredMatch]) -> float:
    return matches[0].score - matches[1].score if len(matches) > 1 else 1.0


def _to_resolved_entity(mention: list[resolution.ScoredMatch]) -> ResolvedEntity:
    best = mention[0]
    return ResolvedEntity(
        code=best.code, resolution_method=best.method, score=best.score, margin=_margin(mention)
    )


def _country_plan_kwargs(
    country_scope: str, region_code: str | None, exclusions: list[ResolvedEntity]
) -> dict:
    """ADR 24 — kwargs de QueryPlan para a dimensão país, dado o scope já
    decidido pelo Supervisor. 'named' fica com countries preenchido pelo
    chamador (mentions resolvidas normalmente); 'all'/'region' nunca têm
    countries (o validator de QueryPlan exige isto)."""
    if country_scope == "named":
        return {"country_scope": "named"}
    if country_scope == "all":
        return {"country_scope": "all"}
    return {"country_scope": "region", "region_code": region_code, "region_exclusions": exclusions}


async def run(state: ESGQueryState) -> ESGQueryState:
    question = state["rewritten"].standalone_question
    country_scope = state["country_scope"]
    indicator_scope = state["indicator_scope"]

    indicator_mentions: list[list[resolution.ScoredMatch]] = []
    if indicator_scope == "named":
        indicator_mentions = await _indicator_mentions(question, state["trace_id"])
        for mention in indicator_mentions:
            if not _indicator_is_confident(mention):
                clarification = await _clarification_for(
                    "indicator_ambiguous", mention, state["trace_id"]
                )
                return {**state, "clarification": clarification, "awaiting_clarification": True}

    if country_scope == "region" and not regions.is_valid_region_code(state["region_code"]):
        clarification = _region_code_clarification(state["trace_id"])
        return {**state, "clarification": clarification, "awaiting_clarification": True}

    countries: list[ResolvedEntity] = []
    exclusions: list[ResolvedEntity] = []

    if country_scope == "named":
        country_mentions = resolution.resolve_country_mentions(question, top_k=TOP_K)
        for mention in country_mentions:
            if not resolution.is_confident(mention):
                clarification = await _clarification_for(
                    "country_ambiguous", mention, state["trace_id"]
                )
                return {**state, "clarification": clarification, "awaiting_clarification": True}
        countries = [_to_resolved_entity(m) for m in country_mentions]
    elif country_scope == "region" and state["region_exclusion_hint"]:
        exclusion_mentions = resolution.resolve_country_mentions(
            state["region_exclusion_hint"], top_k=TOP_K
        )
        for mention in exclusion_mentions:
            if not resolution.is_confident(mention):
                clarification = await _clarification_for(
                    "country_ambiguous", mention, state["trace_id"]
                )
                return {**state, "clarification": clarification, "awaiting_clarification": True}
        exclusions = [_to_resolved_entity(m) for m in exclusion_mentions]

    plan = QueryPlan(
        indicators=[_to_resolved_entity(m) for m in indicator_mentions],
        countries=countries,
        indicator_scope=indicator_scope,
        year=state["year"],
        year_range_start=state["year_range_start"],
        year_range_end=state["year_range_end"],
        **_country_plan_kwargs(country_scope, state["region_code"], exclusions),
    )
    return {
        **state,
        "query_plan": plan,
        "compatibility_check": CompatibilityCheck(compatible=True),
        "clarification": None,
        "awaiting_clarification": False,
    }


async def _ask_and_resolve(
    clarification: ClarificationRequest, trace_id: str, thread_id: str, *, method: str
) -> resolution.ScoredMatch:
    """ADR 33 (docs/decisions.md): NONE_OF_THESE_VALUE é apanhado ANTES de
    validate_resumed_choice — é uma opção genuinamente oferecida (via
    with_decline_option), não teria efeito nenhum se não fosse tratada à
    parte."""
    await record_clarification_offered(trace_id, thread_id, clarification)
    resumed_value = interrupt(clarification.model_dump())
    if resumed_value == NONE_OF_THESE_VALUE:
        await record_clarification_chosen(trace_id, thread_id, resumed_value)
        raise ClarificationDeclined()
    if not validate_resumed_choice(clarification, resumed_value):
        raise ValueError(f"Resumed value {resumed_value!r} not among offered options")
    await record_clarification_chosen(trace_id, thread_id, resumed_value)

    chosen = next(opt for opt in clarification.options if opt.value == resumed_value)
    return resolution.ScoredMatch(code=chosen.value, name=chosen.label, score=1.0, method=method)


async def _ask_for_region(trace_id: str, thread_id: str) -> str:
    """Interrupt() dedicado para region_code inválido (ver
    _region_code_clarification) — devolve o código escolhido diretamente
    (não um ScoredMatch/ResolvedEntity, region_code não é uma entidade
    resolvida pela cascata, é um valor literal do QueryPlan). ADR 33:
    NONE_OF_THESE_VALUE tratado como em _ask_and_resolve."""
    clarification = _region_code_clarification(trace_id)
    await record_clarification_offered(trace_id, thread_id, clarification)
    resumed_value = interrupt(clarification.model_dump())
    if resumed_value == NONE_OF_THESE_VALUE:
        await record_clarification_chosen(trace_id, thread_id, resumed_value)
        raise ClarificationDeclined()
    if not validate_resumed_choice(clarification, resumed_value):
        raise ValueError(f"Resumed value {resumed_value!r} not among offered options")
    await record_clarification_chosen(trace_id, thread_id, resumed_value)
    return resumed_value


async def _resolve_all_mentions(
    kind: str,
    mentions: list[list[resolution.ScoredMatch]],
    trace_id: str,
    thread_id: str,
) -> list[ResolvedEntity]:
    is_confident_fn = (
        _indicator_is_confident if kind == "indicator_ambiguous" else resolution.is_confident
    )
    resolved = []
    for mention in mentions:
        if is_confident_fn(mention):
            resolved.append(_to_resolved_entity(mention))
        else:
            clarification = await _clarification_for(kind, mention, trace_id)
            match = await _ask_and_resolve(
                clarification, trace_id, thread_id, method=mention[0].method
            )
            resolved.append(_to_resolved_entity([match]))
    return resolved


async def clarify(state: ESGQueryState) -> ESGQueryState:
    """Só alcançado (edge condicional em graph.py) quando run() deixou
    awaiting_clarification=True. Recalcula todas as menções do zero (ver
    docstring do módulo) e resolve as que ainda estiverem ambíguas com o
    seu próprio interrupt(), uma de cada vez. country_scope="region" reusa
    o mesmo _resolve_all_mentions para a exclusão (ADR 24) — é só mais uma
    menção de país, a mesma cascata/mecanismo de interrupt.

    ADR 33 (docs/decisions.md): qualquer interrupt() aqui dentro pode
    levantar ClarificationDeclined (utilizador escolheu "nenhuma destas")
    — apanhado num só try/except à volta de toda a resolução, devolvendo
    um estado terminal limpo (query_plan=None) em vez de propagar. graph.
    py trata query_plan=None depois de clarify_query como razão para
    terminar (END), nunca chega a Structured Retrieval sem plano."""
    question = state["rewritten"].standalone_question
    trace_id, thread_id = state["trace_id"], state["thread_id"]
    country_scope = state["country_scope"]
    indicator_scope = state["indicator_scope"]

    try:
        resolved_indicators: list[ResolvedEntity] = []
        if indicator_scope == "named":
            indicator_mentions = await _indicator_mentions(question, trace_id)
            resolved_indicators = await _resolve_all_mentions(
                "indicator_ambiguous", indicator_mentions, trace_id, thread_id
            )

        resolved_countries: list[ResolvedEntity] = []
        resolved_exclusions: list[ResolvedEntity] = []
        region_code = state["region_code"]

        if country_scope == "named":
            country_mentions = resolution.resolve_country_mentions(question, top_k=TOP_K)
            resolved_countries = await _resolve_all_mentions(
                "country_ambiguous", country_mentions, trace_id, thread_id
            )
        elif country_scope == "region":
            if not regions.is_valid_region_code(region_code):
                region_code = await _ask_for_region(trace_id, thread_id)
            if state["region_exclusion_hint"]:
                exclusion_mentions = resolution.resolve_country_mentions(
                    state["region_exclusion_hint"], top_k=TOP_K
                )
                resolved_exclusions = await _resolve_all_mentions(
                    "country_ambiguous", exclusion_mentions, trace_id, thread_id
                )

        plan = QueryPlan(
            indicators=resolved_indicators,
            countries=resolved_countries,
            indicator_scope=indicator_scope,
            year=state["year"],
            year_range_start=state["year_range_start"],
            year_range_end=state["year_range_end"],
            **_country_plan_kwargs(country_scope, region_code, resolved_exclusions),
        )
    except ClarificationDeclined:
        return {
            **state,
            "query_plan": None,
            "clarification": None,
            "awaiting_clarification": False,
            "fallback_level": "no_answer",
        }

    return {
        **state,
        "query_plan": plan,
        "compatibility_check": CompatibilityCheck(compatible=True),
        "clarification": None,
        "awaiting_clarification": False,
    }

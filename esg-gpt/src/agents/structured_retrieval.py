"""Structured Retrieval. Fase 1 (client)/Fase 2.11 (agent), proposta §6.3.

Envolve get_cached_or_fetch (src/tools/worldbank.py) — Redis -> Postgres
api_cache -> API real, já testado — para cada par (indicador, país) do
QueryPlan. ADR 12 deu a QueryPlan listas, não campos singulares: uma
pergunta pode ter vários indicadores e/ou vários países, por isso este
agente busca o produto cartesiano indicators × countries, um RawDataBundle
por par (ADR 22 deu a RawDataBundle indicator_code/country_code/
data_snapshot_id próprios, exatamente para isto — antes só fazia sentido
com QueryPlan singular).

Decisão graduada por coverage_ratio (src/agents/CLAUDE.md), pela PIOR
bundle entre todas as buscadas — simplificação deliberada desta ronda
(um par com cobertura baixa trava a decisão para a pergunta toda, mesmo
que os outros pares estejam completos); refinar para feedback por-par é
trabalho futuro, não âmbito desta primeira versão:
- 1.0 (todas as bundles completas) -> segue, fallback_level="none"
- 0.5-0.99 -> segue, fallback_level="partial" (aviso, não bloqueia)
- <0.5 -> avisa via clarificação resumível (interrupt()) — utilizador
  decide se quer os dados parciais ou prefere refinar a pergunta
- 0.0 -> imediato, sem clarificação (não há nada para "confirmar
  prosseguir" quando não há dado nenhum) — fallback_level="no_answer"

DOIS nós, não um, mesmo motivo do Contextualizador/Query Planning: `run`
faz o fetch (chamadas de rede, não determinístico/caro), `confirm_low_
coverage` só faz o interrupt() — o corpo de um nó reexecuta inteiro ao
retomar de um interrupt() dentro dele, repetir fetches já feitos seria
desperdício (e, em teoria, podia buscar dados diferentes de uma chamada
para a outra).

Fora de âmbito nesta ronda, documentado não esquecido: o outro sinal de
confiança da tabela (frescura de cache, 30 dias -> stale_data) precisa de
um campo `fetched_at` que get_cached_or_fetch/CachedWorldBankData ainda
não devolvem — extensão a fazer quando isso for necessário, não incluída
aqui para não alargar o âmbito aprovado desta tarefa.

Importado `from src.tools import worldbank` (não `from ... import
get_cached_or_fetch` direto) — mesma razão do CI quebrado no início desta
sessão (git log: "patch embed via module reference, not bound name"):
import direto rebentaria mocking em teste (`patch("src.tools.worldbank.
get_cached_or_fetch", ...)` nunca chega a este módulo se o nome já tiver
sido vinculado localmente na importação).

ADR 24 (docs/decisions.md) — âmbito populacional (ADR 18/20): quando
`query_plan.country_scope != "named"`, este agente busca UM
PopulationDataBundle (1 indicador, vários países, `worldbank.
get_cached_or_fetch_bulk`) em vez da lista de RawDataBundle por-par.

ADR 28 (docs/decisions.md) — direção inversa (ADR 18 ponto 2b): quando
`query_plan.indicator_scope == "all"` (sempre com country_scope="named",
garantido antes deste agente correr — ver graph.py/QueryPlan validator),
este agente busca UM IndicatorSurveyBundle (1 país, todo o catálogo,
`worldbank.get_cached_or_fetch` por indicador). Sem atalho bulk
equivalente a country=all para esta direção — a busca é feita em
PARALELO (`asyncio.gather`), mas LIMITADA por um semáforo
(SURVEY_FETCH_CONCURRENCY, ADR 35) — paralelo sem limite esgotava o pool
de ligações do Redis/Postgres quando o catálogo cresceu para 118 (ADR
26 frente 2). Cada fetch individual continua a passar pelo cache de 2
camadas já existente, por isso repetir o mesmo país é rápido da 2ª vez
em diante.
Filtro por tópico (`IndicatorCatalog.topics`) foi considerado (ADR 18
decisão 5) mas fica fora desta ronda — o campo está documentado como
incompleto na fonte, filtrar por ele agora arriscaria excluir
indicadores sem tópico atribuído silenciosamente.

ADR 36 (docs/decisions.md) — quando `query_plan.indicator_scope ==
"none"` (sempre com country_scope="region", validado no QueryPlan), este
agente busca um RegionMembershipBundle ("que países há na UE") — sem
chamada nenhuma ao World Bank, só `regions.get_region_members` +
`resolution.country_names` (dados estáticos já em memória). Sem
coverage_ratio/decisão graduada: composição de grupo é sempre completa,
nunca "em falta" — fallback_level fica sempre "none", nunca passa por
`confirm_low_coverage`.

As quatro formas de dado nunca coexistem no mesmo estado (raw_data XOR
population_data XOR indicator_survey XOR region_membership) — a mesma
decisão graduada por coverage_ratio aplica-se às primeiras três, só a
mensagem da clarificação muda.

ADR 45 (docs/decisions.md) — quando `query_plan.year` está preenchido
(um ÚNICO ano nomeado na pergunta), este agente verifica que esse ano
tem valor real nos dados devolvidos ANTES de aceitar coverage_ratio da
série toda como suficiente — fallback_level="no_answer" se não tiver,
nunca substituição silenciosa por outro ano já presente na mesma série
(o bug confirmado ao vivo, "taxa de pobreza em 2030" a devolver 2021
sem aviso). Aplica-se aos dois caminhos que têm noção de ano
(raw_data/`_fetch_all` e population_data/`_fetch_population` via
`worldbank.get_cached_or_fetch_bulk`); indicator_survey nunca tem
`year` no QueryPlan que o alimenta (ADR 28, sempre country_scope
="named" + indicator_scope="all", ortogonal a `year`).
"""

import asyncio
import logging

from langgraph.types import interrupt

from src.agents.clarification import (
    record_clarification_chosen,
    record_clarification_offered,
    validate_resumed_choice,
)
from src.api.db import get_session_factory
from src.models.contracts import (
    ClarificationOption,
    ClarificationRequest,
    IndicatorSurveyBundle,
    PopulationDataBundle,
    QueryPlan,
    RawDataBundle,
    RegionMembershipBundle,
)
from src.models.db import AuditLog
from src.models.state import ESGQueryState
from src.tools import regions, resolution, worldbank

logger = logging.getLogger(__name__)


async def _record_audit_event(trace_id: str, event_type: str, details: dict) -> None:
    session_factory = get_session_factory()
    async with session_factory() as session, session.begin():
        session.add(AuditLog(trace_id=trace_id, event_type=event_type, details=details))
    logger.info(event_type, extra={"trace_id": trace_id})


LOW_COVERAGE_THRESHOLD = 0.5

# ADR 35 (docs/decisions.md) — achado ao vivo ao crescer o catálogo de 82
# para 118 (ADR 26 frente 2): o fan-out paralelo puro do ADR 28
# (asyncio.gather sem limite) rebentava MaxConnectionsError no pool do
# Redis (default redis-py: 100 ligações) e teria rebentado também no
# pool do Postgres (default SQLAlchemy: 5 + 10 overflow = 15) num cache
# frio, onde get_cached_or_fetch cai para a camada Postgres/API real por
# indicador. Um semáforo limita a concorrência real sem voltar a
# sequencial — 20 é generoso face ao teto do Postgres (nunca o satura)
# e uma fração pequena do teto do Redis, com margem para outros pedidos
# concorrentes no mesmo processo.
SURVEY_FETCH_CONCURRENCY = 20


async def _fetch_all(plan: QueryPlan) -> list[RawDataBundle]:
    bundles = []
    for indicator in plan.indicators:
        for country in plan.countries:
            cached = await worldbank.get_cached_or_fetch(indicator.code, country.code)
            bundles.append(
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
            )
    return bundles


async def _fetch_population(plan: QueryPlan) -> PopulationDataBundle:
    indicator_code = plan.indicators[0].code
    if plan.country_scope == "all":
        country_codes = None
    else:
        excluded = {e.code for e in plan.region_exclusions}
        country_codes = regions.get_region_members(plan.region_code, exclude=excluded)

    values, year, coverage_ratio, cache_hit = await worldbank.get_cached_or_fetch_bulk(
        indicator_code, country_codes, requested_year=plan.year
    )
    return PopulationDataBundle(
        indicator_code=indicator_code,
        values=values,
        year=year,
        coverage_ratio=coverage_ratio,
        cache_hit=cache_hit,
    )


def _fetch_region_membership(plan: QueryPlan) -> RegionMembershipBundle:
    """ "Que países há na UE" (ADR 36) — sem I/O de rede nenhum, regions.
    json e countries.json já estão em memória (cache dos módulos regions/
    resolution). Sempre "completo" — não há noção de "membro em falta",
    ao contrário dos outros bundles; fallback_level fica sempre "none"."""
    excluded = {e.code for e in plan.region_exclusions}
    member_codes = regions.get_region_members(plan.region_code, exclude=excluded)
    names = resolution.country_names(member_codes)
    return RegionMembershipBundle(
        region_code=plan.region_code,
        members={code: names.get(code, code) for code in member_codes},
        count=len(member_codes),
    )


def _latest_value(values: dict[str, float | None]) -> float | None:
    """Valor mais recente não-nulo de uma série {ano: valor} — ADR 28:
    cada indicador do IndicatorSurveyBundle é julgado pela SUA PRÓPRIA
    série (nunca alinhado a um "ano comum" com outros indicadores, ao
    contrário de PopulationDataBundle)."""
    for year in sorted(values, key=int, reverse=True):
        if values[year] is not None:
            return values[year]
    return None


async def _fetch_survey(plan: QueryPlan) -> IndicatorSurveyBundle:
    country_code = plan.countries[0].code
    codes = await worldbank.list_catalog_codes()

    semaphore = asyncio.Semaphore(SURVEY_FETCH_CONCURRENCY)

    async def _bounded_fetch(code: str):
        async with semaphore:
            return await worldbank.get_cached_or_fetch(code, country_code)

    cached_list = await asyncio.gather(*(_bounded_fetch(code) for code in codes))

    values = {cached["indicator_code"]: _latest_value(cached["values"]) for cached in cached_list}
    non_null = sum(1 for v in values.values() if v is not None)
    coverage_ratio = (non_null / len(values)) if values else 0.0
    all_cache_hit = all(cached["cache_hit"] for cached in cached_list)

    return IndicatorSurveyBundle(
        country_code=country_code,
        values=values,
        coverage_ratio=coverage_ratio,
        cache_hit=all_cache_hit,
    )


def _low_coverage_clarification(worst: RawDataBundle, trace_id: str) -> ClarificationRequest:
    return ClarificationRequest(
        type="low_coverage",
        options=[
            ClarificationOption(
                value="proceed",
                label=(
                    f"Sim, mostra os dados disponíveis para {worst.indicator_code}/"
                    f"{worst.country_code} ({worst.coverage_ratio:.0%} de cobertura)"
                ),
            ),
            ClarificationOption(value="refine", label="Não, quero refinar a pergunta"),
        ],
        trace_id=trace_id,
    )


def _low_coverage_population_clarification(
    bundle: PopulationDataBundle, trace_id: str
) -> ClarificationRequest:
    return ClarificationRequest(
        type="low_coverage",
        options=[
            ClarificationOption(
                value="proceed",
                label=(
                    f"Sim, mostra os dados disponíveis para {bundle.indicator_code} em "
                    f"{bundle.year} ({bundle.coverage_ratio:.0%} de cobertura)"
                ),
            ),
            ClarificationOption(value="refine", label="Não, quero refinar a pergunta"),
        ],
        trace_id=trace_id,
    )


def _low_coverage_survey_clarification(
    bundle: IndicatorSurveyBundle, trace_id: str
) -> ClarificationRequest:
    return ClarificationRequest(
        type="low_coverage",
        options=[
            ClarificationOption(
                value="proceed",
                label=(
                    f"Sim, mostra os indicadores disponíveis para {bundle.country_code} "
                    f"({bundle.coverage_ratio:.0%} do catálogo com dados)"
                ),
            ),
            ClarificationOption(value="refine", label="Não, quero refinar a pergunta"),
        ],
        trace_id=trace_id,
    )


async def run(state: ESGQueryState) -> ESGQueryState:
    plan = state["query_plan"]
    if plan is None:
        raise ValueError("structured_retrieval.run called before query_plan was set")

    if plan.indicator_scope == "none":
        # ADR 36 — checado ANTES do ramo country_scope!="named" abaixo:
        # indicator_scope="none" exige country_scope="region" (validado
        # no QueryPlan), o que cairia nesse ramo e tentaria plan.
        # indicators[0] — sempre vazio aqui, IndexError garantido.
        membership = _fetch_region_membership(plan)
        return {**state, "region_membership": membership, "fallback_level": "none"}

    if plan.country_scope != "named":
        try:
            bundle = await _fetch_population(plan)
        except TimeoutError as exc:
            # ADR 50 — API do World Bank indisponível após retries
            # (src/tools/worldbank.py). Nenhum bundle para guardar, só
            # admitir a falha em vez de rebentar graph.ainvoke().
            logger.error("structured_retrieval_api_timeout", extra={"trace_id": state["trace_id"]})
            await _record_audit_event(state["trace_id"], "api_timeout", {"error": str(exc)})
            return {**state, "fallback_level": "no_answer"}
        if bundle.coverage_ratio == 0.0:
            logger.info(
                "structured_retrieval_population_no_data",
                extra={"indicator_code": bundle.indicator_code},
            )
            return {**state, "population_data": bundle, "fallback_level": "no_answer"}
        if bundle.coverage_ratio < LOW_COVERAGE_THRESHOLD:
            clarification = _low_coverage_population_clarification(bundle, state["trace_id"])
            return {
                **state,
                "population_data": bundle,
                "clarification": clarification,
                "awaiting_clarification": True,
            }
        fallback_level = "none" if bundle.coverage_ratio == 1.0 else "partial"
        return {**state, "population_data": bundle, "fallback_level": fallback_level}

    if plan.indicator_scope == "all":
        try:
            survey = await _fetch_survey(plan)
        except TimeoutError as exc:
            logger.error("structured_retrieval_api_timeout", extra={"trace_id": state["trace_id"]})
            await _record_audit_event(state["trace_id"], "api_timeout", {"error": str(exc)})
            return {**state, "fallback_level": "no_answer"}
        if survey.coverage_ratio == 0.0:
            logger.info(
                "structured_retrieval_survey_no_data",
                extra={"country_code": survey.country_code},
            )
            return {**state, "indicator_survey": survey, "fallback_level": "no_answer"}
        if survey.coverage_ratio < LOW_COVERAGE_THRESHOLD:
            clarification = _low_coverage_survey_clarification(survey, state["trace_id"])
            return {
                **state,
                "indicator_survey": survey,
                "clarification": clarification,
                "awaiting_clarification": True,
            }
        fallback_level = "none" if survey.coverage_ratio == 1.0 else "partial"
        return {**state, "indicator_survey": survey, "fallback_level": fallback_level}

    try:
        bundles = await _fetch_all(plan)
    except TimeoutError as exc:
        logger.error("structured_retrieval_api_timeout", extra={"trace_id": state["trace_id"]})
        await _record_audit_event(state["trace_id"], "api_timeout", {"error": str(exc)})
        return {**state, "fallback_level": "no_answer"}
    worst = min(bundles, key=lambda b: b.coverage_ratio)

    if plan.year is not None and any(b.values.get(str(plan.year)) is None for b in bundles):
        # ADR 45 — o ano pedido pode estar ausente da série (nunca
        # devolvido pela API, ex. um ano futuro) OU presente mas nulo;
        # `.get()` cobre os dois. `RawDataBundle` já traz a série
        # inteira, coverage_ratio alto NÃO significa que o ANO PEDIDO
        # tem dado — nunca substituir silenciosamente por outro ano já
        # presente na mesma série (confirmado ao vivo no caminho de
        # âmbito populacional, mesmo bug, ver get_cached_or_fetch_bulk).
        logger.info(
            "structured_retrieval_requested_year_missing",
            extra={
                "year": plan.year,
                "indicator_code": worst.indicator_code,
                "country_code": worst.country_code,
            },
        )
        return {**state, "raw_data": bundles, "fallback_level": "no_answer"}

    if plan.year_range_start is not None:
        # ADR 48 — mais brando que o ano único acima de propósito: um
        # intervalo pedido ("emissões entre 2010 e 2021") é honesto mesmo
        # com anos individuais em falta lá dentro — invariante #4 já
        # trata isso como N/A dentro da série, não como falha total (ao
        # contrário de UM ano específico substituído por outro, que é
        # sempre enganador). Só bloqueia se NENHUM ano do intervalo
        # pedido tiver dado real nalgum bundle — aí não há nada honesto
        # para mostrar dentro do que foi pedido.
        requested_years = range(plan.year_range_start, plan.year_range_end + 1)
        if any(
            all(bundle.values.get(str(y)) is None for y in requested_years) for bundle in bundles
        ):
            logger.info(
                "structured_retrieval_requested_year_range_empty",
                extra={
                    "year_range_start": plan.year_range_start,
                    "year_range_end": plan.year_range_end,
                    "indicator_code": worst.indicator_code,
                    "country_code": worst.country_code,
                },
            )
            return {**state, "raw_data": bundles, "fallback_level": "no_answer"}

    if worst.coverage_ratio == 0.0:
        logger.info(
            "structured_retrieval_no_data",
            extra={"indicator_code": worst.indicator_code, "country_code": worst.country_code},
        )
        return {**state, "raw_data": bundles, "fallback_level": "no_answer"}

    if worst.coverage_ratio < LOW_COVERAGE_THRESHOLD:
        clarification = _low_coverage_clarification(worst, state["trace_id"])
        return {
            **state,
            "raw_data": bundles,
            "clarification": clarification,
            "awaiting_clarification": True,
        }

    fallback_level = "none" if worst.coverage_ratio == 1.0 else "partial"
    return {**state, "raw_data": bundles, "fallback_level": fallback_level}


async def confirm_low_coverage(state: ESGQueryState) -> ESGQueryState:
    """Só deve ser alcançado (edge condicional em graph.py) quando
    run() marcou awaiting_clarification=True por cobertura <0.5, em
    qualquer uma das três formas de dado (raw_data XOR population_data
    XOR indicator_survey)."""
    if state["population_data"] is not None:
        clarification = _low_coverage_population_clarification(
            state["population_data"], state["trace_id"]
        )
    elif state["indicator_survey"] is not None:
        clarification = _low_coverage_survey_clarification(
            state["indicator_survey"], state["trace_id"]
        )
    else:
        bundles = state["raw_data"]
        if bundles is None:
            raise ValueError(
                "confirm_low_coverage called before run() populated raw_data/population_data"
            )
        worst = min(bundles, key=lambda b: b.coverage_ratio)
        clarification = _low_coverage_clarification(worst, state["trace_id"])

    await record_clarification_offered(state["trace_id"], state["thread_id"], clarification)
    resumed_value = interrupt(clarification.model_dump())
    if not validate_resumed_choice(clarification, resumed_value):
        raise ValueError(f"Resumed value {resumed_value!r} not among offered options")
    await record_clarification_chosen(state["trace_id"], state["thread_id"], resumed_value)

    fallback_level = "partial" if resumed_value == "proceed" else "no_answer"
    return {
        **state,
        "clarification": None,
        "awaiting_clarification": False,
        "fallback_level": fallback_level,
    }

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
`indicator_scope` fica sempre "named" nesta ronda (ADR 18 ponto 2b, ainda
não implementado) — só o primeiro/único indicador do QueryPlan é usado
aqui. As duas formas de dado nunca coexistem no mesmo estado (raw_data
XOR population_data) — a mesma decisão graduada por coverage_ratio aplica-
se a ambas, só a mensagem da clarificação muda.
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
    PopulationDataBundle,
    QueryPlan,
    RawDataBundle,
)
from src.models.state import ESGQueryState
from src.tools import regions, worldbank

logger = logging.getLogger(__name__)

LOW_COVERAGE_THRESHOLD = 0.5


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
        indicator_code, country_codes
    )
    return PopulationDataBundle(
        indicator_code=indicator_code,
        values=values,
        year=year,
        coverage_ratio=coverage_ratio,
        cache_hit=cache_hit,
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


async def run(state: ESGQueryState) -> ESGQueryState:
    plan = state["query_plan"]
    if plan is None:
        raise ValueError("structured_retrieval.run called before query_plan was set")

    if plan.country_scope != "named":
        bundle = await _fetch_population(plan)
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

    bundles = await _fetch_all(plan)
    worst = min(bundles, key=lambda b: b.coverage_ratio)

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
    qualquer uma das duas formas de dado (raw_data XOR population_data)."""
    if state["population_data"] is not None:
        clarification = _low_coverage_population_clarification(
            state["population_data"], state["trace_id"]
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

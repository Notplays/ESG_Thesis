"""Shared LangGraph state. Fase 2.1 (IMPLEMENTATION_PLAN.md), proposta §6.

Transcrito da proposta v10.1 (congelada) — a spine que todos os agentes em
src/agents/ leem e escrevem. Não importar agentes daqui; só o inverso.
"""

from typing import Literal, TypedDict

from src.models.contracts import (
    AnalysisResult,
    ClarificationRequest,
    CompatibilityCheck,
    GuardrailsReport,
    IndicatorSurveyBundle,
    LineageEntry,
    PopulationDataBundle,
    QueryPlan,
    RankedChunk,
    RawDataBundle,
    RegionMembershipBundle,
    RetrievedChunk,
    RewrittenQuestion,
    Turn,
    VerificationReport,
)


class ESGQueryState(TypedDict):
    # entrada e identidade
    raw_message: str
    thread_id: str
    trace_id: str
    user_sub: str  # user_id lógico da API key validada (§5.3, ADR 3)
    # contextualização (§5.18)
    history_window: list[Turn] | None
    rewritten: RewrittenQuestion | None
    # pipeline
    # "off_topic" não estava na proposta original — extensão (ADR 11/12,
    # docs/decisions.md) para o Supervisor recusar perguntas fora do
    # domínio ESG antes de gastar recursos a resolver indicador/país.
    # "system"/"explain_previous" (ADR 41) — small talk/sobre o sistema,
    # e proveniência de uma resposta já dada — nós terminais, mesmo
    # padrão do off_topic, sem passar por Query Planning/Retrieval.
    question_type: Literal[
        "lookup", "derived_analysis", "interpretive", "off_topic", "system", "explain_previous"
    ]
    # ADR 24 — âmbito populacional (ADR 18/20): decidido no Supervisor
    # (LLM), consumido por Query Planning para montar o QueryPlan.
    # region_exclusion_hint é texto CRU (ex. "Espanha"), resolvido pela
    # cascata de país já existente, não aqui. indicator_scope (ADR 28) é
    # a direção inversa (ADR 18 ponto 2b) — mesma origem/consumidor.
    # "none" (ADR 36) é uma 3ª extensão — pergunta sobre a composição de
    # um grupo em si, nunca sobre um indicador.
    country_scope: Literal["named", "all", "region"]
    indicator_scope: Literal["named", "all", "none"]
    region_code: str | None
    region_exclusion_hint: str | None
    # ADR 45 — um único ano nomeado na pergunta, mesma origem/consumidor
    # de region_code (Supervisor -> Query Planning -> QueryPlan.year).
    year: int | None
    # ADR 48 — intervalo explícito de anos, mutuamente exclusivo com year,
    # mesma origem/consumidor.
    year_range_start: int | None
    year_range_end: int | None
    query_plan: QueryPlan | None
    clarification: ClarificationRequest | None
    awaiting_clarification: bool
    compatibility_check: CompatibilityCheck | None
    # ADR 22: lista, não RawDataBundle único — QueryPlan pode ter vários
    # indicadores/países (ADR 12), um bundle por par. data_snapshot_id
    # deixou de ser campo próprio aqui (cada bundle já tem o seu).
    raw_data: list[RawDataBundle] | None
    # ADR 24 — country_scope="all"/"region" (âmbito populacional, ADR 18)
    # usa este campo em vez de raw_data (formas de dado incompatíveis:
    # RawDataBundle é 1 indicador+1 país por vários anos, isto é 1
    # indicador+1 ano por vários países). Nunca ambos preenchidos.
    population_data: PopulationDataBundle | None
    # ADR 28 — indicator_scope="all" (direção inversa do ADR 24, ADR 18
    # ponto 2b): 1 país, muitos indicadores. Nunca preenchido junto com
    # raw_data/population_data (só uma das três formas por pergunta).
    indicator_survey: IndicatorSurveyBundle | None
    # ADR 36 — indicator_scope="none": "que países há na UE", nenhum
    # indicador envolvido. Nunca preenchido junto com raw_data/
    # population_data/indicator_survey (só uma das quatro formas).
    region_membership: RegionMembershipBundle | None
    analysis_result: AnalysisResult | None
    context: list[RetrievedChunk] | None
    reranked_context: list[RankedChunk] | None
    verification: VerificationReport | None
    guardrails_report: GuardrailsReport | None
    answer_lineage: list[LineageEntry] | None
    # ADR 41 — ponte provisória: nenhum agente escrevia texto final
    # nenhum antes disto (Report, Fase 5/6, ainda não existe) — off_topic
    # já terminava silencioso, "system"/"explain_previous" tinham o
    # mesmo destino sem isto. Só estes dois nós escrevem aqui por agora;
    # o Report vai vir a ser o escritor único quando for construído.
    final_answer: str | None
    # operação
    fallback_level: Literal["none", "partial", "no_answer"]
    prompt_versions: dict[str, str]
    token_usage: dict[str, int]
    status: Literal[
        "pending",
        "verified",
        "delivered_low_confidence",
        "completed",
        "degraded",
    ]

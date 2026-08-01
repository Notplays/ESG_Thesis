"""Pydantic contracts exchanged between agents. Fase 2.1 (IMPLEMENTATION_PLAN.md).

Every agent in src/agents/ takes/returns one of these (or ESGQueryState in
state.py); no free text crosses an agent boundary.

Only the 6 contracts Fase 2's own agents actually consume are filled in
(Turn, RewrittenQuestion, ClarificationRequest, QueryPlan,
CompatibilityCheck, RawDataBundle) — the rest stay TODO stubs until the
phase that builds their consumer (Análise/Fase 3, RAG/Fase 4,
Verificação+Relatório/Fase 5); filling them in now would mean guessing
fields without the agent code that actually shapes them.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class Turn(BaseModel):
    """One prior message in a thread. §5.18."""

    role: Literal["user", "assistant"]
    content: str
    timestamp: datetime


class RewrittenQuestion(BaseModel):
    """Contextualizer output. §5.18, §6.0."""

    # ADR 16 (docs/decisions.md): field names taken verbatim from the
    # proposal's own `RewrittenQuestion {...}` notation — dev note, kept
    # out of the docstring so it isn't serialized into the JSON schema
    # injected on every LLM call (src/tools/llm.py).
    standalone_question: str
    used_history: bool
    confidence: float = Field(ge=0.0, le=1.0)
    interpretation_note: str | None = None  # shown to user only when used_history=True


class ClarificationOption(BaseModel):
    """One candidate in a ClarificationRequest — value is what a resumed
    answer is validated against (§5.16), label is what gets shown.

    ADR 32 (docs/decisions.md): description is optional, populated only
    for indicator_ambiguous (from IndicatorCatalog.long_definition/
    source_note, ADR 30) — helps distinguish candidates whose names are
    too similar to tell apart from label alone. None for country_
    ambiguous (no equivalent data source)."""

    value: str
    label: str
    description: str | None = None


class ClarificationRequest(BaseModel):
    """Resumable clarification, offered via interrupt(). §5.16."""

    type: Literal[
        "indicator_ambiguous",
        "country_ambiguous",
        "topic_broad",
        "low_coverage",
        "incompatible",
        "context_confirmation",  # Contextualizador, confiança <0.75 (§5.18)
    ]
    options: list[ClarificationOption]
    trace_id: str
    # ADR 43 (docs/decisions.md): True quando o candidato semântico top-1
    # fica abaixo de SEMANTIC_FLOOR_THRESHOLD — as opções continuam a ser
    # oferecidas (rejeitar de vez arriscava recusar indicadores que
    # genuinamente existem, confirmado ao vivo: uma frase code-switched
    # sobre "GDP growth", indicador real, pontuava só 0.478, quase
    # indistinguível dos 0.472 de uma pergunta sobre "GDP per capita",
    # que genuinamente não existe no catálogo — nenhum piso escalar
    # separa os dois casos com segurança). Em vez de recusar, o pedido
    # fica igual, só com este aviso explícito de que nenhuma opção é uma
    # correspondência forte — "claims fracas são sinalizadas, nunca
    # bloqueadas" (CLAUDE.md), aplicado aqui à resolução de indicador em
    # vez de à fundamentação do RAG.
    low_confidence: bool = False


class ResolvedEntity(BaseModel):
    """Um indicador ou país resolvido pela cascata híbrida, com a
    proveniência da própria resolução (ADR 12, docs/decisions.md —
    mudança de âmbito para suportar múltiplas entidades por pergunta,
    ex. "CO2 do Brasil e da Índia"). Cada entidade tem a sua própria
    linhagem porque, numa comparação, uma pode ter resolvido por exact e
    outra por semântico/clarificação — não faz sentido um score/margin
    únicos para o QueryPlan inteiro."""

    code: str
    resolution_method: Literal["exact", "fuzzy", "semantic"]
    score: float = Field(ge=0.0, le=1.0)
    margin: float


class QueryPlan(BaseModel):
    """Output of the hybrid resolution cascade. §5.16, §6.2. Listas, não
    campos singulares — ADR 12: uma pergunta pode legitimamente referir
    mais do que um indicador e/ou país (comparação entre entidades), não
    só múltiplos anos de uma mesma entidade (isso já era coberto por
    RawDataBundle.values ser um dict por ano). thresholds (0.85/0.10 ou
    0.5/0.10 para semântico) são provisórios per proposta — enforced pelo
    agente de resolução, não validados aqui.

    ADR 24 (docs/decisions.md): country_scope estende ADR 12 para o outro
    sentido — nem sempre há país(es) NOMEADO(S) (ex. "qual o país com
    maior X", "média da UE exceto Espanha"). countries fica vazio quando
    country_scope != "named"; region_code referencia scripts/regions.json
    (ADR 20), region_exclusions são ResolvedEntity porque passam pela
    MESMA cascata de país já existente, não texto cru.

    ADR 28 (docs/decisions.md): indicator_scope implementa a direção
    inversa do ADR 18 ponto 2b — "quantos indicadores há para Portugal".
    "all" não tem equivalente a "region" (não há agrupamento de
    indicadores). A combinação indicator_scope="all" com country_scope!=
    "named" (ADR 18 decisão 1: "dá-me tudo sobre todos", sem resposta
    razoável) nunca chega a este validador — é travada mais cedo, no
    routing do grafo (graph.py, _route_after_supervisor), antes de
    Query Planning sequer correr; o validador continua a rejeitá-la aqui
    como defesa em profundidade.

    ADR 36 (docs/decisions.md): indicator_scope="none" é uma pergunta
    sobre a COMPOSIÇÃO de um grupo em si ("que países há na UE"), nunca
    sobre um indicador — só faz sentido com country_scope="region" (um
    país sozinho ou "todos os países" não têm "membros" para listar).
    QueryPlan continua a existir para esta pergunta (region_code é
    literalmente o dado que falta resolver), mas Structured Retrieval
    produz um RegionMembershipBundle em vez de qualquer RawDataBundle/
    PopulationDataBundle/IndicatorSurveyBundle."""

    indicators: list[ResolvedEntity] = Field(default_factory=list)
    countries: list[ResolvedEntity] = Field(default_factory=list)
    country_scope: Literal["named", "all", "region"] = "named"
    indicator_scope: Literal["named", "all", "none"] = "named"
    region_code: str | None = None
    region_exclusions: list[ResolvedEntity] = Field(default_factory=list)
    # ADR 45 (docs/decisions.md): UM ano específico nomeado na pergunta
    # ("CO2 emissions in 2021"). Antes deste campo, nenhum ano pedido era
    # verificado contra os dados devolvidos — Structured Retrieval
    # substituía silenciosamente por outro ano real quando o pedido não
    # existia (confirmado ao vivo, "taxa de pobreza em 2030" devolvia 2021).
    year: int | None = None
    # ADR 48 (docs/decisions.md): um INTERVALO explícito de anos ("entre
    # 2010 e 2021"), mutuamente exclusivo com `year` — o Supervisor extrai
    # um OU outro, nunca os dois (validado abaixo). Dois inteiros em vez de
    # `tuple[int, int]` — mais simples de validar e de gerar via saída
    # estruturada do LLM. Aberto ("desde 2000", sem fim explícito) NÃO
    # preenche isto — fica null, mesmo comportamento de antes (série
    # completa, sem verificação de intervalo).
    year_range_start: int | None = None
    year_range_end: int | None = None

    @model_validator(mode="after")
    def _scope_consistent(self) -> "QueryPlan":
        if self.country_scope == "named" and not self.countries:
            raise ValueError("country_scope='named' requires at least one resolved country")
        if self.country_scope != "named" and self.countries:
            raise ValueError(f"country_scope={self.country_scope!r} must not set countries")
        if self.country_scope == "region" and not self.region_code:
            raise ValueError("country_scope='region' requires region_code")
        if self.country_scope != "region" and (self.region_code or self.region_exclusions):
            raise ValueError("region_code/region_exclusions only apply to country_scope='region'")
        if self.indicator_scope == "named" and not self.indicators:
            raise ValueError("indicator_scope='named' requires at least one resolved indicator")
        if self.indicator_scope != "named" and self.indicators:
            raise ValueError(f"indicator_scope={self.indicator_scope!r} must not set indicators")
        if self.indicator_scope == "all" and self.country_scope != "named":
            raise ValueError("indicator_scope='all' requires country_scope='named' (ADR 28)")
        if self.indicator_scope == "none" and self.country_scope != "region":
            raise ValueError("indicator_scope='none' requires country_scope='region' (ADR 36)")
        if (self.year_range_start is None) != (self.year_range_end is None):
            raise ValueError("year_range_start/year_range_end must both be set or both null")
        if self.year_range_start is not None and self.year_range_start > self.year_range_end:
            raise ValueError("year_range_start must not be after year_range_end")
        if self.year is not None and self.year_range_start is not None:
            raise ValueError("year and year_range are mutually exclusive")
        return self


class CompatibilityCheck(BaseModel):
    """Indicator/country applicability check. §5.16 (Fase 2 scan Tipo A).

    ADR 6 (docs/decisions.md): piloted 3 of the geographically-riskiest
    indicators, found no real incompatibility case that isn't already
    covered by coverage_ratio=0 — no rule set behind this model yet, it's
    wired for the future but callers should expect compatible=True unless
    that decision gets reopened."""

    compatible: bool
    reason: str | None = None


class SupervisorDecision(BaseModel):
    """Classificação do Supervisor — despacha o tipo de pergunta. §6.1."""

    # ADR 16 (docs/decisions.md): o docstring de uma classe Pydantic é
    # serializado no JSON schema injetado no prompt em CADA chamada
    # (src/tools/llm.py) — um docstring longo é tokens pagos sempre, não
    # só documentação. "off_topic" é uma extensão sobre a proposta
    # original (só previa lookup/derived_analysis/interpretive) — ver ADR
    # 11/12/14 para o porquê e o que falta construir a jusante; não
    # repetido aqui para não voltar a inflar o schema. country_scope/
    # region_code/region_exclusion_hint são a extensão do ADR 24 (âmbito
    # populacional, ADR 18/20) — region_exclusion_hint é o texto CRU de
    # uma exclusão mencionada (ex. "Espanha"), resolvido depois pela MESMA
    # cascata de país do Query Planning, não aqui. indicator_scope é a
    # extensão do ADR 28 (direção inversa, ADR 18 ponto 2b); "none" é a
    # extensão do ADR 36 (pergunta sobre a composição de um grupo em si,
    # "que países há na UE" — nunca sobre um indicador). "system" e
    # "explain_previous" são a extensão do ADR 41: small talk/perguntas
    # sobre o próprio sistema, e pedidos de proveniência de uma resposta
    # já dada (fórmula, fonte) — nunca "explica melhor"/aprofunda uma
    # afirmação interpretativa, isso continua "interpretive" (a resposta
    # original é um resumo do corpus, quase sempre há mais para dizer;
    # "explain_previous" só serve perguntas com resposta ÚNICA e já
    # completa em state, nunca gera substância nova).
    question_type: Literal[
        "lookup", "derived_analysis", "interpretive", "off_topic", "system", "explain_previous"
    ]
    country_scope: Literal["named", "all", "region"] = "named"
    indicator_scope: Literal["named", "all", "none"] = "named"
    region_code: str | None = None
    region_exclusion_hint: str | None = None
    # ADR 45 — um ÚNICO ano nomeado na pergunta (ver QueryPlan.year).
    year: int | None = None
    # ADR 48 — intervalo explícito de anos, mutuamente exclusivo com
    # `year` (ver QueryPlan.year_range_start/_end para a semântica completa).
    year_range_start: int | None = None
    year_range_end: int | None = None
    reason: str


class SystemAnswer(BaseModel):
    """LLM output for src/agents/system.py (ADR 41) — small talk /
    "what can you help me with" questions. `answer` is phrased freely by
    the LLM, but constrained to the fixed system description injected in
    the prompt — no ESG data, no external facts, nothing to verify."""

    answer: str


class ExplainPreviousAnswer(BaseModel):
    """LLM output for src/agents/explain_previous.py (ADR 41) — asks for
    the provenance/method of an answer already given this thread (a
    formula, a data source). `answer` must be a REPHRASING of the known
    facts already computed deterministically from state and injected in
    the prompt — never new information; enforced by instruction, not by
    this schema (same trust boundary as every other LLM call here)."""

    answer: str


class RawDataBundle(BaseModel):
    """World Bank API result bundle. §6.3. Mirrors the shape of
    src/tools/worldbank.py's CachedWorldBankData.

    ADR 22 (docs/decisions.md): the original docstring said this
    deliberately did NOT repeat indicator_code/country_code/
    data_snapshot_id since they were "already on QueryPlan" — written
    before ADR 12 gave QueryPlan LIST fields (multiple indicators/
    countries per question). One RawDataBundle per (indicator, country)
    pair is now possible, so each bundle must self-identify, or a list of
    them is unusable — restored as real fields instead."""

    indicator_code: str
    country_code: str
    values: dict[str, float | None]  # {"2020": 123.4, "2021": None} — null = missing
    coverage_ratio: float = Field(ge=0.0, le=1.0)
    first_year: int | None
    last_year: int | None
    cache_hit: bool
    data_snapshot_id: str


class PopulationDataBundle(BaseModel):
    """1 indicador, muitos países — "país com maior X"/"média da UE
    exceto Y" (ADR 18 ponto 4, ADR 20, ADR 24). Ano ÚNICO para todos os
    países (ADR 18 decisão 2 — nunca MRV por país, isso misturaria anos
    diferentes silenciosamente entre países); coverage_ratio reflete
    quantos dos países pedidos têm valor não-nulo NESSE ano. Contrato
    deliberadamente separado de RawDataBundle (não um dict com chave
    ambígua ano-ou-país) — mesma razão do ADR 12 para não reaproveitar um
    único campo com dois significados possíveis."""

    indicator_code: str
    values: dict[str, float | None]  # {"BRA": 4.2, "PRT": None, ...} country_code -> valor
    year: int
    coverage_ratio: float = Field(ge=0.0, le=1.0)
    cache_hit: bool


class IndicatorSurveyBundle(BaseModel):
    """1 país, muitos indicadores — "quantos indicadores há para X"/"que
    indicadores tem X" (ADR 18 ponto 4/2b, ADR 28). Direção inversa de
    PopulationDataBundle, mas SEM "ano comum" a impor — cada indicador é
    julgado pela SUA PRÓPRIA série temporal, nunca comparado a outro (ADR
    18 decisão 6, nenhuma comparação entre indicadores), por isso values
    guarda o valor MAIS RECENTE disponível de cada indicador do catálogo,
    não um ano fixo partilhado. cache_hit só é True se TODAS as chamadas
    por-indicador vieram de cache — ao contrário de PopulationDataBundle
    (1 chamada só), aqui é sempre uma mistura na prática após o primeiro
    pedido para um país (ver src/tools/worldbank.py, sem atalho bulk
    equivalente a country=all para esta direção)."""

    country_code: str
    values: dict[str, float | None]  # {"EN.ATM.CO2E.PC": 4.2, ...} indicator_code -> valor recente
    coverage_ratio: float = Field(ge=0.0, le=1.0)
    cache_hit: bool


class RegionMembershipBundle(BaseModel):
    """ "Que países há na UE"/"que países são de rendimento alto" — ADR
    36 (docs/decisions.md). Pergunta sobre a COMPOSIÇÃO de um grupo em
    si, nunca sobre um indicador — indicator_scope="none" no QueryPlan é
    o único caso em que isto é produzido, e é sempre determinístico
    (scripts/regions.json, nunca inventado/estimado pelo LLM). Sem
    coverage_ratio/cache_hit como os outros bundles: não há noção de
    "dado em falta" aqui, a lista de membros ou está completa ou o
    region_code é inválido (rejeitado mais cedo, ver graph.py)."""

    region_code: str
    members: dict[str, str]  # {"PRT": "Portugal", ...} country_code -> nome
    count: int


class AnalysisResult(BaseModel):
    """Sandbox execution result. §5.13, §6.4. `output` is None whenever
    `error` is set — mutually exclusive, never both populated. `code` is
    echoed back (not just held by the caller) so the audit log entry
    (analysis.py, Fase 3.2) can be built from this object alone.

    `method_description`/`formula`/`formula_with_values` are NOT set by
    src/tools/sandbox.py (a generic driver with no notion of "calculation
    method" — every construction site there leaves them at the default)
    — analysis.py fills them in from GeneratedAnalysisCode right after
    getting this object back, the same way RewrittenQuestion.
    interpretation_note lives inside that agent's own output rather than
    as a separate state key. ADR 40: exist so the eventual Report (Fase
    5/6) can state the calculation method used (e.g. "total % change,
    not CAGR") AND show the arithmetic itself (symbolic, then with the
    real numbers substituted in) instead of silently picking one
    interpretation of an ambiguous derived question — the user corrects
    it via a normal follow-up if it's not what they meant, no
    interrupt()/clarification round needed, and can verify the numbers
    by inspection instead of trusting the output blindly."""

    code: str
    output: float | int | str | dict | list | None
    stdout: str
    error: str | None
    method_description: str = ""
    formula: str = ""
    formula_with_values: str = ""


class GeneratedAnalysisCode(BaseModel):
    """LLM output for the Analysis agent (Fase 3.2, §6.4) — the pandas
    code itself, nothing else. Executed by src/tools/sandbox.py, never
    trusted directly; the sandbox's isolation is the actual safety
    boundary (deploy/sandbox/run.py docstring), not schema validation."""

    code: str
    method_description: str = Field(
        description=(
            "Short, plain-language description of the calculation method "
            "used, in the same language as the question — e.g. 'total "
            "percentage change from 2010 to 2021, not compound annual "
            "growth rate'. Always populate this, even when the question "
            "has only one reasonable reading."
        )
    )
    formula: str = Field(
        description=(
            "The same calculation as a general formula, using short "
            "descriptive labels instead of code identifiers or raw numbers "
            "— e.g. '(valor de 2021 − valor de 2010) / valor de 2010 × 100'. "
            "Same language as the question."
        )
    )
    formula_with_values: str = Field(
        description=(
            "The exact same formula as `formula`, with the real numbers "
            "from `data` substituted in place of each label, ending in the "
            "computed result — e.g. '(15.0 − 25.0) / 25.0 × 100 = −40.0'. "
            "Must match what `code` actually computes; never round or "
            "simplify the numbers differently than the code does."
        )
    )


class RetrievedChunk(BaseModel):
    """Pre-rerank RAG chunk. §5.7 estágio 1."""

    # TODO: chunk_id, text, metadata, score


class RankedChunk(BaseModel):
    """Post-rerank RAG chunk. §5.7 estágio 2."""

    # TODO: chunk_id, text, metadata, rerank_score


class VerificationReport(BaseModel):
    """Numeric + grounding verification. §5.2, §6.6."""

    # TODO: numeric_report, grounding_report (skipped/no_corpus_coverage aware)


class GuardrailsReport(BaseModel):
    """Guardrails AI schema/PII pass. §5.2."""

    # TODO: passed, reask_count, violations


class LineageEntry(BaseModel):
    """Per-number lineage. §5.8."""

    # TODO: value, indicator_code, country_code, year, api_call_timestamp, cache_hit

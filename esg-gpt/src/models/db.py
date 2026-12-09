"""SQLAlchemy ORM models — persistence layer. JSONB (Postgres-only, always
self-hosted). These are the ORM/persistence models; the Pydantic contracts
exchanged between agents/tools live in src/models/contracts.py — a
different object, not to be confused with these.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from src.models.sanitize import without_nuls as _without_nuls


class NulSafe(TypeDecorator):
    """Um tipo de coluna que deixa cair os NUL à ESCRITA.

    Aqui e não em cada `session.add` porque são cinco os sítios que escrevem
    auditoria e cada um deles escreve texto vindo de um LLM: uma sanitização por
    chamador é uma que se esquece. Observado ao vivo (ADR 178): o código gerado
    para uma normalização levava um NUL, o INSERT do `analysis_completed`
    rebentou com `UntranslatableCharacter`, e a exceção subiu do tool — uma
    análise CORRETA chegou ao modelo como erro inesperado.

    `cache_ok` porque a transformação depende só do valor, não do dialeto."""

    cache_ok = True

    def process_bind_param(self, value, dialect):
        return _without_nuls(value)


class SafeJSONB(NulSafe):
    impl = JSONB


class SafeText(NulSafe):
    impl = Text


class Base(DeclarativeBase):
    pass


class User(Base):
    """API key holders — each key maps to a logical user_id per role."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role IN ('user', 'jury', 'reviewer', 'experimenter', 'visitor')",
            name="ck_users_role",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    role: Mapped[str] = mapped_column(String(32))
    api_key_hash: Mapped[str] = mapped_column(String(128), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Visitor(Base):
    """A person approved to use Ártemis on the public site (ADR 437).

    One email, one visitor, one row in `users` with the role `visitor`: the
    audit and the rate limit follow the same path as every other user. The
    session token's hash lives in `users.api_key_hash`; the one-use login
    link's hash lives here.
    """

    __tablename__ = "visitors"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id"), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | revoked
    credit_usd: Mapped[float] = mapped_column(Numeric(10, 6), default=0)
    spent_usd: Mapped[float] = mapped_column(Numeric(10, 6), default=0)
    login_token_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    login_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The session ends here on the server too, not only when the cookie does.
    session_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AccessRequest(Base):
    """A request for access or for more credit, waiting for David (ADR 437)."""

    __tablename__ = "access_requests"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(254), index=True)
    reason: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(16))  # access | credit
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    review_token_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    review_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ip_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditLog(Base):
    """Central observability log — failure taxonomy (api_timeout |
    unresolvable_indicator | low_confidence_routing | reranker_below_threshold
    | llm_timeout | llm_api_error | schema_refused | sandbox_error |
    injection_suspected | cost_budget_exceeded) plus per-request
    prompt_versions/token_usage. Source for Grafana's Postgres datasource."""

    __tablename__ = "audit_log"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    thread_id: Mapped[str | None] = mapped_column(String(64), index=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.user_id"), index=True)
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    prompt_versions: Mapped[dict | None] = mapped_column(SafeJSONB)
    token_usage: Mapped[dict | None] = mapped_column(SafeJSONB)
    details: Mapped[dict | None] = mapped_column(SafeJSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class QuestionTrace(Base):
    """One row per question — the text and the structure behind it.

    Split from audit_log deliberately. audit_log is operational telemetry
    (failure taxonomy, prompt versions, token usage) and stays at 180
    days; this holds USER CONTENT and the decomposition derived from it,
    so it gets a shorter life (90 days) under the same data-minimization
    argument that justified the 7-day retention of conversation state.

    Why it has to exist at all: everything here otherwise lives only in
    the LangGraph checkpoint, which retention deletes after 7 days —
    while the audit row that references it survives for 180. A week
    later, a `delivered_incomplete` row said an answer was incomplete and
    nothing said what had been asked. Fase 7's results cannot come from
    storage that outlives its own meaning.

    Joined to audit_log on trace_id, which is already one per HTTP
    request — that is, one per question. No second identifier is
    introduced."""

    __tablename__ = "question_trace"

    trace_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    thread_id: Mapped[str | None] = mapped_column(String(64), index=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.user_id"), index=True)
    locale: Mapped[str | None] = mapped_column(String(16))

    raw_message: Mapped[str | None] = mapped_column(SafeText)
    standalone_question: Mapped[str | None] = mapped_column(SafeText)
    used_history: Mapped[bool | None] = mapped_column(Boolean)

    # The ADR 74 decomposition, verbatim: one entry per request, each with
    # its in_scope flag, indicator phrase and countries.
    intents: Mapped[list | None] = mapped_column(SafeJSONB)
    uncovered_requests: Mapped[list | None] = mapped_column(SafeJSONB)
    unmatched_mentions: Mapped[list | None] = mapped_column(SafeJSONB)
    unsupported_parts: Mapped[list | None] = mapped_column(SafeJSONB)
    unservable_requests: Mapped[list | None] = mapped_column(SafeJSONB)
    suggested_follow_ups: Mapped[list | None] = mapped_column(SafeJSONB)
    # Error codes the tools returned this turn (ADR 102). The axis
    # unservable_requests cannot carry: a tool that FAILED is not a tool
    # that is MISSING, and without this column a triage cannot tell
    # genuine demand for a new tool from a week of a flaky API.
    tool_failures: Mapped[list | None] = mapped_column(SafeJSONB)
    # No out_of_scope column (ADR 89): it duplicated the intents above,
    # which already carry each request's text and its in_scope flag — and
    # duplicated it as the MODEL's copy of the briefing, which can drift
    # from the Contextualizer's original without anything noticing. The
    # field still exists in state, where it is the channel the model uses
    # to return the out-of-scope requests it was told to relay verbatim.
    # Country groups the question actually asked for ("EU", "ASEAN"), as
    # opposed to the countries they expand into. The bulk snapshot records
    # only the expanded set — 27 ISO3 keys in a JSONB — so without this
    # nothing says the request was "the European Union" rather than a
    # hand-listed set of 27, and a country excluded by the agent makes the
    # set stop matching the group at all.
    regions_requested: Mapped[list | None] = mapped_column(SafeJSONB)
    coverage_retry_done: Mapped[bool | None] = mapped_column(Boolean)

    verification: Mapped[dict | None] = mapped_column(SafeJSONB)
    # Fundamentação da prosa (§5.2, 4.5). Coluna à parte de `verification`
    # porque as duas naturezas são diferentes — determinística sobre números,
    # contínua sobre texto — e a §7.2 reporta-as em métricas separadas. Guarda
    # o relatório inteiro: a groundedness por condição da H3 não se recompõe a
    # partir de uma média (ADR 156).
    grounding: Mapped[dict | None] = mapped_column(SafeJSONB)
    # As ferramentas que o agente escolheu chamar, por ordem e com repetições
    # (§7.2, ADR 157). É a evidência da H2 e nada a guardava: o audit_log tinha
    # os tokens por passo e esta tabela o resultado, mas não o caminho.
    tools_invoked: Mapped[list | None] = mapped_column(SafeJSONB)
    # Qual dos três regimes da §5.2 produziu a resposta: numeric | grounded |
    # knowledge_mode | none. Indexado porque a §7.2 segmenta a groundedness
    # por ele — partições disjuntas, para uma média poder ser calculada.
    answer_regime: Mapped[str | None] = mapped_column(String(32), index=True)
    status: Mapped[str | None] = mapped_column(String(48), index=True)
    fallback_level: Mapped[str | None] = mapped_column(String(16), index=True)
    terminal_reason: Mapped[str | None] = mapped_column(String(48))
    iteration_count: Mapped[int | None] = mapped_column(Integer)
    # Seconds from the start of the HTTP request that produced the answer to
    # the report node (ADR 414); a resumed clarification counts from the
    # resume, not from the person's reading time.
    latency_s: Mapped[float | None] = mapped_column(Float)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class IndicatorCatalog(Base):
    """Ingested from /v2/indicator/{code} plus the richer per-indicator
    metadata endpoint (long_definition onward) — see
    src/tools/worldbank.py:fetch_indicator_metadata. Not every indicator
    has every field (e.g. WGI indicators have no statistical_methodology);
    None means the World Bank doesn't provide it, not an ingestion error.
    other_notes is a SEPARATE field from statistical_methodology, not a
    fallback merged into it — some indicators have both populated with
    different content (e.g. SI.POV.GINI); for WGI indicators, which have no
    statistical_methodology, other_notes is where the real methodology
    lives. Typed String columns, not JSONB, since these are scalars unlike
    `topics`."""

    __tablename__ = "indicator_catalog"

    indicator_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    # `esg` são os indicadores CURADOS, os que a tese reporta e os únicos que a
    # resolução semântica conhece. `denominator` são dados de APOIO — população,
    # PIB, área, força de trabalho — que existem só para dividir por eles
    # (ADR 177).
    #
    # Sem esta coluna os dois vivem na mesma tabela e o job mensal apaga os
    # denominadores: a reconciliação trata `esg_indicators.json` como o catálogo
    # desejado COMPLETO e elimina o que não está lá. Foi o utilizador que
    # levantou o problema, e é ele que define a fronteira — um denominador não
    # é um indicador ESG a menos, é outra coisa.
    role: Mapped[str] = mapped_column(String(16), default="esg", server_default="esg", index=True)
    name: Mapped[str] = mapped_column(String(256))
    unit: Mapped[str | None] = mapped_column(String(64))  # e.g. "Percent of GDP" or "Index (0-100)"
    source_note: Mapped[str | None] = mapped_column(
        String
    )  # e.g. "World Bank national accounts data, and OECD National Accounts data files."
    source_organization: Mapped[str | None] = mapped_column(String)
    # e.g. [{"id": "19", "value": "Poverty"}, {"id": "22", "value": "Inequality"}]
    topics: Mapped[list | None] = mapped_column(SafeJSONB)
    long_definition: Mapped[str | None] = mapped_column(String)
    periodicity: Mapped[str | None] = mapped_column(String)
    # aggregation_method can be a full sentence for WGI indicators (not a
    # short word like "Weighted average"/"Sum"), so it's unbounded like the
    # other free-text fields. e.g. "Weighted average", "Sum", or "The WGI
    # aggregate is the simple average of the six individual indicators,
    # each of which is based on a different number of underlying data points."
    aggregation_method: Mapped[str | None] = mapped_column(String)
    development_relevance: Mapped[str | None] = mapped_column(String)  # e.g. "High"/"Medium"/"Low"
    # e.g. "Data availability is limited for some countries." or "The
    # indicator is not available for all years."
    limitations_and_exceptions: Mapped[str | None] = mapped_column(String)
    # e.g. "The indicator is calculated as the ratio of the number of
    # people living below the national poverty line to the total population."
    statistical_methodology: Mapped[str | None] = mapped_column(String)
    other_notes: Mapped[str | None] = mapped_column(String)  # e.g. "Additional notes."
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ApiCache(Base):
    """Durable layer behind Redis — Redis stays the hot path (short TTL);
    this table survives a Redis flush and audits World Bank API calls."""

    __tablename__ = "api_cache"

    cache_key: Mapped[str] = mapped_column(String(256), primary_key=True)
    indicator_code: Mapped[str] = mapped_column(String(32), index=True)
    country_code: Mapped[str] = mapped_column(String(8), index=True)
    response: Mapped[dict] = mapped_column(SafeJSONB)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class BulkApiCache(Base):
    """The bulk equivalent of ApiCache — durable Postgres read tier behind
    Redis for get_cached_or_fetch_bulk, mirroring the per-country path's
    Redis -> Postgres -> API cascade so the bulk path doesn't skip straight
    to the API on every Redis miss. Mutable — UPSERTed on cache_key, unlike
    BulkDataSnapshot which stays INSERT-only for lineage."""

    __tablename__ = "bulk_api_cache"

    # Longer than ApiCache.cache_key (256): a country_selector can be an
    # explicit list of dozens of ISO3 codes, not a single country.
    cache_key: Mapped[str] = mapped_column(String(1024), primary_key=True)
    indicator_code: Mapped[str] = mapped_column(String(32), index=True)
    country_selector: Mapped[str] = mapped_column(String(1024), index=True)
    response: Mapped[dict] = mapped_column(SafeJSONB)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class IndicatorOptionTranslation(Base):
    """A tradução de uma opção de clarificação, PERMANENTE (ADR 328).

    Só para mostrar: a resolução continua em inglês. A chave inclui a versão do
    prompt de tradução e um hash do texto inglês do catálogo — uma versão nova
    do prompt, ou o Banco Mundial a renomear um indicador, traduz de novo sem
    ninguém ter de limpar nada."""

    __tablename__ = "indicator_option_translation"

    indicator_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    locale: Mapped[str] = mapped_column(String(16), primary_key=True)
    prompt_version: Mapped[str] = mapped_column(String(64), primary_key=True)
    source_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DataSnapshot(Base):
    """Immutable — INSERT only, never UPDATE: replaying the same
    data_snapshot_id must always reproduce the same output."""

    __tablename__ = "data_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    indicator_code: Mapped[str] = mapped_column(String(32), index=True)
    country_code: Mapped[str] = mapped_column(String(8), index=True)
    # {"2020": 123.4, "2021": None} — null = missing
    values: Mapped[dict] = mapped_column(SafeJSONB)
    coverage_ratio: Mapped[float]
    first_year: Mapped[int | None]
    last_year: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class BulkDataSnapshot(Base):
    """The bulk equivalent of DataSnapshot, one row per fetch_indicator_across_countries
    call instead of one per country — get_cached_or_fetch_bulk's whole point
    is answering "many countries, one year" with a SINGLE API/DB round trip;
    writing one DataSnapshot per country here would silently reintroduce the
    N-write cost that design avoids. Immutable — INSERT only, same
    replay-reproduces-the-same-output guarantee as DataSnapshot."""

    __tablename__ = "bulk_data_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    indicator_code: Mapped[str] = mapped_column(String(32), index=True)
    year: Mapped[int] = mapped_column(index=True)
    # {"PRT": 4.2, "BRA": None, ...} — null = missing
    values: Mapped[dict] = mapped_column(SafeJSONB)
    coverage_ratio: Mapped[float]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class PromptVersion(Base):
    """Never edit a shipped version in place; rollback = flip is_active."""

    __tablename__ = "prompt_versions"
    __table_args__ = (Index("ix_prompt_versions_name_version", "name", "version", unique=True),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[str] = mapped_column(String(32))
    template: Mapped[str] = mapped_column(String)
    is_active: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OpsRun(Base):
    """One run of a host job (backup, restore_test), written by the script when
    it ends (ADR 415). Grafana alerts on the absence of a recent ok row, which
    also catches a script that died half-way and wrote nothing."""

    __tablename__ = "ops_runs"
    __table_args__ = (Index("ix_ops_runs_job_finished_at", "job", "finished_at"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    job: Mapped[str] = mapped_column(String(32))
    ok: Mapped[bool] = mapped_column(Boolean)
    detail: Mapped[str | None] = mapped_column(Text)
    finished_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class AnalysisQueueEntry(Base):
    """Posterior-analysis queue — never blocks the response, offline
    annotation only."""

    __tablename__ = "analysis_queue"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'reviewed')", name="ck_analysis_queue_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    reason: Mapped[str] = mapped_column(String(64))  # low_confidence_grounding | knowledge_mode
    payload: Mapped[dict] = mapped_column(SafeJSONB)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    annotation: Mapped[dict | None] = mapped_column(SafeJSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

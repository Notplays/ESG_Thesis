"""SQLAlchemy ORM models — persistence layer. Fase 1.2 (IMPLEMENTATION_PLAN.md).

7 tabelas exigidas pelo plano: users, audit_log, indicator_catalog, api_cache,
data_snapshots, prompt_versions, analysis_queue. JSONB (Postgres-only, de
propósito — self-hosted, nunca outro backend, ver CLAUDE.md "Qdrant/Postgres/
Redis self-hosted"). Estes são os modelos ORM (persistência); os contratos
Pydantic trocados entre agentes vivem em src/models/contracts.py — não são
o mesmo objeto e não devem ser confundidos.
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class User(Base):
    """API key holders (§5.3, ADR 3 — docs/decisions.md). Não Entra ID: cada
    key mapeia para um user_id lógico por papel."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role IN ('user', 'jury', 'reviewer', 'experimenter')",
            name="ck_users_role",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    role: Mapped[str] = mapped_column(String(32))
    api_key_hash: Mapped[str] = mapped_column(String(128), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuditLog(Base):
    """Registo central de observabilidade — §5.9 failure taxonomy (api_timeout |
    unresolvable_indicator | low_confidence_routing | reranker_below_threshold |
    llm_timeout | sandbox_error | guardrails_validation_failed |
    injection_suspected | cost_budget_exceeded) + prompt_versions/token_usage
    por pedido. Fonte do datasource Postgres do Grafana (§5.9)."""

    __tablename__ = "audit_log"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    thread_id: Mapped[str | None] = mapped_column(String(64), index=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.user_id"), index=True)
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    prompt_versions: Mapped[dict | None] = mapped_column(JSONB)
    token_usage: Mapped[dict | None] = mapped_column(JSONB)
    details: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class IndicatorCatalog(Base):
    """Ingerido de /v2/indicator/{code} (ver skill worldbank-api) — source_note
    é o campo mais próximo de uma descrição que esse endpoint tem.

    ADR 27/30 (docs/decisions.md): os campos abaixo (long_definition em
    diante) vêm de um endpoint DIFERENTE e mais rico, descoberto depois —
    GET /v2/en/sources/{source_id}/series/{code}/metadata — que resolve o
    gap de source_note vazio para vários indicadores. source_id varia por
    indicador (nunca fixo — confirmado ao vivo: 3 para os WGI, 57 para
    outros, não um valor único "75 para a maioria" como se assumiu
    inicialmente); lido da resposta do PRÓPRIO /v2/indicator/{code} de
    cada indicador (campo source.id), nunca hardcoded. Nem todo indicador
    tem todos os campos (ex. os WGI não têm statistical_methodology) —
    None é o valor real quando o World Bank não o disponibiliza, não um
    erro de ingestão. other_notes é um campo À PARTE de
    statistical_methodology, não um fallback fundido nele — confirmado ao
    vivo que alguns indicadores têm os dois preenchidos com conteúdo
    DIFERENTE ao mesmo tempo (ex. SI.POV.GINI); para os WGI, que não têm
    statistical_methodology, other_notes é onde a metodologia real vive
    (descrição passo-a-passo do Unobserved Components Model) — descoberta
    do próprio utilizador ao inspecionar a página de metadados do
    DataBank, não estava nos 14 campos originalmente listados no ADR 27.
    Colunas tipadas (String/Text), não JSONB — ao contrário de topics,
    estes são escalares, não uma lista estruturada; mesma razão que já
    levou source_note/source_organization a serem String em vez de
    JSONB."""

    __tablename__ = "indicator_catalog"

    indicator_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(256))
    unit: Mapped[str | None] = mapped_column(String(64))
    source_note: Mapped[str | None] = mapped_column(String)
    source_organization: Mapped[str | None] = mapped_column(String)
    topics: Mapped[list | None] = mapped_column(JSONB)  # [{"id": "19", "value": "..."}, ...]
    long_definition: Mapped[str | None] = mapped_column(String)
    periodicity: Mapped[str | None] = mapped_column(String)
    # aggregation_method: achado ao vivo ao re-ingerir o catálogo real —
    # para os indicadores WGI (source=3) é uma frase inteira ("Indicators
    # ... aggregated using the Unobserved Components Model..."), não a
    # palavra curta ("Weighted average"/"Sum") assumida ao desenhar o
    # schema; String(64) rebentou StringDataRightTruncation ao ingerir
    # GOV_WGI_CC.EST. Sem limite, como os outros campos de texto livre.
    aggregation_method: Mapped[str | None] = mapped_column(String)
    development_relevance: Mapped[str | None] = mapped_column(String)
    limitations_and_exceptions: Mapped[str | None] = mapped_column(String)
    statistical_methodology: Mapped[str | None] = mapped_column(String)
    other_notes: Mapped[str | None] = mapped_column(String)
    last_synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ApiCache(Base):
    """Camada persistente atrás do Redis (§5.5) — Redis continua o hot path
    (TTL curto, chave = pergunta normalizada); esta tabela sobrevive a um
    flush do Redis e serve de trilha de auditoria de chamadas WB API."""

    __tablename__ = "api_cache"

    cache_key: Mapped[str] = mapped_column(String(256), primary_key=True)
    indicator_code: Mapped[str] = mapped_column(String(32), index=True)
    country_code: Mapped[str] = mapped_column(String(8), index=True)
    response: Mapped[dict] = mapped_column(JSONB)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DataSnapshot(Base):
    """Imutável — §5.8. Só INSERT, nunca UPDATE: re-execução com o mesmo
    data_snapshot_id tem de dar o mesmo output, sempre."""

    __tablename__ = "data_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    indicator_code: Mapped[str] = mapped_column(String(32), index=True)
    country_code: Mapped[str] = mapped_column(String(8), index=True)
    values: Mapped[dict] = mapped_column(JSONB)  # {"2020": 123.4, "2021": None} — null = missing
    coverage_ratio: Mapped[float]
    first_year: Mapped[int | None]
    last_year: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class PromptVersion(Base):
    """§5.6 — nunca editar a versão em vigor; rollback = mudar is_active."""

    __tablename__ = "prompt_versions"
    __table_args__ = (Index("ix_prompt_versions_name_version", "name", "version", unique=True),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[str] = mapped_column(String(32))
    template: Mapped[str] = mapped_column(String)
    is_active: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AnalysisQueueEntry(Base):
    """§5.2 — fila de análise posterior (ex-fila de revisão humana): nunca
    bloqueia a resposta, é anotação offline."""

    __tablename__ = "analysis_queue"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'reviewed')", name="ck_analysis_queue_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    reason: Mapped[str] = mapped_column(String(64))  # low_confidence_grounding | knowledge_mode
    payload: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    annotation: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

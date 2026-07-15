"""Pydantic contracts exchanged between agents. Fase 2.1 (IMPLEMENTATION_PLAN.md).

Skeleton only — fields listed as TODOs per proposal section; no validation
logic implemented yet. Every agent in src/agents/ takes/returns one of these
(or ESGQueryState in state.py); no free text crosses an agent boundary.
"""

from pydantic import BaseModel


class Turn(BaseModel):
    """One prior message in a thread. §5.18."""

    # TODO: role, content, timestamp


class RewrittenQuestion(BaseModel):
    """Contextualizer output. §5.18, §6.0."""

    # TODO: standalone_question, used_history, confidence, interpretation_note


class ClarificationRequest(BaseModel):
    """Resumable clarification, offered via interrupt(). §5.16, §6.10."""

    # TODO: type (indicator_ambiguous | country_ambiguous | topic_broad |
    # low_coverage | incompatible), options, trace_id


class QueryPlan(BaseModel):
    """Output of the hybrid resolution cascade. §5.16, §6.2."""

    # TODO: indicator_code, country_code, resolution_method, score, margin


class CompatibilityCheck(BaseModel):
    """Indicator/country applicability check. §5.16 (Fase 2 scan Tipo A)."""

    # TODO: compatible, reason


class RawDataBundle(BaseModel):
    """World Bank API result bundle. §6.3."""

    # TODO: values, coverage_ratio, first_year, last_year, cache_hit


class AnalysisResult(BaseModel):
    """Sandbox execution result. §5.13, §6.4."""

    # TODO: output, code, stdout, error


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

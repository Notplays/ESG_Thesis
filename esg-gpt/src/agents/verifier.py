"""Verifier. Fase 5 (IMPLEMENTATION_PLAN.md), proposta §5.2, §6.6.

Guardrails (schema/PII, re-ask max.2) → validate_numeric_match (exato,
auto-corrige; corre nos TRÊS regimes incl. Knowledge Mode) →
check_grounding condicional: low_context=True → GroundingReport(skipped,
no_corpus_coverage, llm_knowledge_mode=True) + flag obrigatório; senão →
citation matching contínuo (RAGAS faithfulness), <0.75 → entrega com
aviso de baixa confiança + audit + fila de análise posterior (NUNCA
bloqueia) → build_lineage.
"""

from src.models.state import ESGQueryState


async def run(state: ESGQueryState) -> ESGQueryState:
    raise NotImplementedError("Fase 5: Verificação")

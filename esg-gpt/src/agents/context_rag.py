"""Context RAG agent. Fase 4 (IMPLEMENTATION_PLAN.md), proposta §5.7, §6.5.

Três estágios CONFIGURÁVEIS (ablation H3): HyDE (query-path only — o tipo
HydeRewrite nunca é aceite por nenhuma função do answer-path, confinamento
testado) → retrieve(mode dense|hybrid RRF) → rerank (cross-encoder local,
top-10→top-3). low_context = reranker<0.4 AND recall_risk alto →
Knowledge Mode (proposta §5.2).
"""

from src.models.state import ESGQueryState


async def run(state: ESGQueryState) -> ESGQueryState:
    raise NotImplementedError("Fase 4: Contexto RAG")

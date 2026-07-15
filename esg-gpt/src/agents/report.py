"""Report agent. Fase 5 (IMPLEMENTATION_PLAN.md), proposta §6.7.

generate_answer + render_chart + log_audit (prompt versions, tokens,
lineage, trace_id). Verify-before-release: nunca faz streaming do texto
final (SSE de progresso por passo é do Supervisor/graph, não deste nó).
"""

from src.models.state import ESGQueryState


async def run(state: ESGQueryState) -> ESGQueryState:
    raise NotImplementedError("Fase 5: Relatório")

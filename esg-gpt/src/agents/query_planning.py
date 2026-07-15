"""Query Planning. Fase 2.5-2.7 (IMPLEMENTATION_PLAN.md), proposta §5.16, §6.2.

Cascata híbrida de resolução: exact/fuzzy (rapidfuzz/Postgres) → semântico
(coleção Qdrant indicator_metadata) → resolve (score>=0.85, margem>=0.10,
provisórios) ou clarifica com top-3 concretos via interrupt() +
checkpointer Postgres (thread_id, TTL 30min). check_compatibility
condicionado ao scan Tipo A da Fase 2 (docs/decisions.md).
"""

from src.models.state import ESGQueryState


async def run(state: ESGQueryState) -> ESGQueryState:
    raise NotImplementedError("Fase 2: Planeamento de Query")

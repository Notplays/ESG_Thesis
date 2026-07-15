"""Embeddings client. Fase 4 (IMPLEMENTATION_PLAN.md), proposta §5.17.

`text-embedding-3-small` (1536 dims) via Azure AI Foundry, desde a Fase 1
em todas as fases. SIMÉTRICO — sem prefixos query/passage, sem task_type
(regra E5 não se aplica). Um teste dedicado confirma a AUSÊNCIA de
prefixos; validação de dimensão (1536) na integração.
"""

EMBEDDING_DIM = 1536


async def embed(texts: list[str]) -> list[list[float]]:
    raise NotImplementedError("Fase 4: cliente de embeddings via Azure Foundry")

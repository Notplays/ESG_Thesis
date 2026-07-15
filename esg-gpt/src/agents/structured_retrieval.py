"""Structured Retrieval. Fase 1 (client)/Fase 2 (agent), proposta §6.3.

get_cached_or_fetch (src/tools/worldbank.py) + store_snapshot; coverage_ratio
explícito (dados em falta nunca inferidos) com decisão graduada
(1.0 / 0.5-0.99 partial / <0.5 avisa via clarificação / 0.0 imediato).
"""

from src.models.state import ESGQueryState


async def run(state: ESGQueryState) -> ESGQueryState:
    raise NotImplementedError("Fase 2: Recuperação Estruturada")

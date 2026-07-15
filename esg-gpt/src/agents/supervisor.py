"""Supervisor / router. Fase 2.8 (IMPLEMENTATION_PLAN.md), proposta §6.1.

Classifica question_type em lookup | derived_analysis | interpretive e
despacha; coordena fallbacks (§6.8); regista prompt_versions. lookup NÃO
passa pelo RAG — API direta + verificação determinística.
"""

from src.models.state import ESGQueryState


async def run(state: ESGQueryState) -> ESGQueryState:
    raise NotImplementedError("Fase 2: Supervisor")

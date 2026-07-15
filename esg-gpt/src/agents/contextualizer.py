"""Contextualizer. Fase 2.4 (IMPLEMENTATION_PLAN.md), proposta §5.18, §6.0.

Corre antes do Supervisor quando a thread tem histórico. history_window
(token-capped ~2000) só é lido AQUI — nunca chega ao Supervisor nem aos
agentes de resposta (teste dedicado obrigatório). used_history=True →
interpretation_note exibida na resposta; confiança <0.75 → confirmação via
clarificação retomável (interrupt()).
"""

from src.models.state import ESGQueryState


async def run(state: ESGQueryState) -> ESGQueryState:
    raise NotImplementedError("Fase 2: Contextualizador")

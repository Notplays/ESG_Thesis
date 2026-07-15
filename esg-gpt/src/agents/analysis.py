"""Analysis agent. Fase 3 (IMPLEMENTATION_PLAN.md), proposta §5.13, §6.4.

Código pandas gerado → run_in_sandbox (src/tools/sandbox.py) → auditado com
trace_id. Falha do sandbox → fallback textual do Supervisor (nunca
propagação de erro para o utilizador sem fallback).
"""

from src.models.state import ESGQueryState


async def run(state: ESGQueryState) -> ESGQueryState:
    raise NotImplementedError("Fase 3: Agente de Análise")

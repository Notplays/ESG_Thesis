"""Report agent. Fase 5 (IMPLEMENTATION_PLAN.md), proposta §6.7.

generate_answer + render_chart + log_audit (prompt versions, tokens,
lineage, trace_id). Verify-before-release: nunca faz streaming do texto
final (SSE de progresso por passo é do Supervisor/graph, não deste nó).

Decisão de desenho em aberto, documentada não esquecida: como redigir o
aviso quando fallback_level="partial" (structured_retrieval.py, banda
0.5-0.99 de coverage_ratio) — hoje é só uma flag no estado, nenhum texto
é construído em lado nenhum para esta banda. O único precedente de texto
sobre cobertura existente (`_low_coverage_*_clarification`, banda <0.5)
só mostra a percentagem agregada ("70% de cobertura"), nunca enumera os
pontos em falta. Os pontos específicos NÃO se perdem — RawDataBundle/
PopulationDataBundle/IndicatorSurveyBundle.values têm `None` explícito
exatamente nos anos/países/indicadores sem dado, por isso "faltam 2015 e
2018" é perfeitamente construível a partir do que já está em
state["raw_data"/"population_data"/"indicator_survey"] — só ninguém o
faz ainda. Decidir aqui, ao construir este agente, entre percentagem
agregada (mais curto, já é o precedente) ou enumerar os pontos concretos
(mais rastreável, mais verboso) — mesma lógica para analysis_result.error
(ADR 39/40: distinguir "divisão por zero"/indefinido matematicamente de
outras falhas do sandbox, ex. timeout, em vez de um "sem resposta"
genérico único).
"""

from src.models.state import ESGQueryState


async def run(state: ESGQueryState) -> ESGQueryState:
    raise NotImplementedError("Fase 5: Relatório")

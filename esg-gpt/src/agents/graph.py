"""LangGraph assembly. Fase 2.9 (IMPLEMENTATION_PLAN.md — item 9, testes
de routing/confinamento de histórico, depende disto existir).

Liga Contextualizador → Supervisor → Planeamento de Query. Só
question_type="lookup" continua para Planeamento — os outros regimes
(derived_analysis, interpretive) ainda não têm agente a jusante
(Recuperação Estruturada/Análise/Contexto RAG, Fases 3-4); off_topic
termina aqui mesmo, corretamente, sem gastar recursos a resolver
indicador/país para uma pergunta fora do domínio ESG (ADR 11/14).

RECURSION_LIMIT é a guarda contra runaway do grafo (§5.5) — passa-se
como config ao invocar (`config={"recursion_limit": RECURSION_LIMIT, ...}`),
não ao compilar (o LangGraph não aceita isto em `.compile()`).
"""

from langgraph.graph import END, StateGraph

from src.agents import contextualizer, query_planning, supervisor
from src.models.state import ESGQueryState

RECURSION_LIMIT = 25


def _needs_context_confirmation(state: ESGQueryState) -> str:
    rewritten = state["rewritten"]
    if rewritten is not None and rewritten.confidence < contextualizer.CONFIDENCE_THRESHOLD:
        return "confirm_context"
    return "supervise"


def _route_after_supervisor(state: ESGQueryState) -> str:
    if state["question_type"] == "lookup":
        return "plan_query"
    return END


def _needs_query_clarification(state: ESGQueryState) -> str:
    return "clarify_query" if state["awaiting_clarification"] else END


def build_graph(checkpointer):
    return (
        StateGraph(ESGQueryState)
        .add_node("contextualize", contextualizer.run)
        .add_node("confirm_context", contextualizer.confirm_low_confidence)
        .add_node("supervise", supervisor.run)
        .add_node("plan_query", query_planning.run)
        .add_node("clarify_query", query_planning.clarify)
        .set_entry_point("contextualize")
        .add_conditional_edges(
            "contextualize",
            _needs_context_confirmation,
            {"confirm_context": "confirm_context", "supervise": "supervise"},
        )
        .add_edge("confirm_context", "supervise")
        .add_conditional_edges(
            "supervise", _route_after_supervisor, {"plan_query": "plan_query", END: END}
        )
        .add_conditional_edges(
            "plan_query", _needs_query_clarification, {"clarify_query": "clarify_query", END: END}
        )
        .add_edge("clarify_query", END)
        .compile(checkpointer=checkpointer)
    )

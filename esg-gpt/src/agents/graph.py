"""LangGraph assembly. Fase 2.9 (IMPLEMENTATION_PLAN.md — item 9, testes
de routing/confinamento de histórico, depende disto existir).

Liga Contextualizador → Supervisor → Planeamento de Query → Recuperação
Estruturada (ADR 22 — Fase 2.11, o agente que faltava desde a Fase 2). Só
question_type="lookup" continua para Planeamento — derived_analysis/
interpretive ainda não têm agente a jusante (Análise/Contexto RAG, Fases
3-4); off_topic termina logo no Supervisor (ADR 11/14).

RECURSION_LIMIT é a guarda contra runaway do grafo (§5.5) — passa-se
como config ao invocar (`config={"recursion_limit": RECURSION_LIMIT, ...}`),
não ao compilar (o LangGraph não aceita isto em `.compile()`).
"""

from langgraph.graph import END, StateGraph

from src.agents import contextualizer, query_planning, structured_retrieval, supervisor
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
    return "clarify_query" if state["awaiting_clarification"] else "retrieve_data"


def _needs_coverage_confirmation(state: ESGQueryState) -> str:
    return "confirm_coverage" if state["awaiting_clarification"] else END


def build_graph(checkpointer):
    return (
        StateGraph(ESGQueryState)
        .add_node("contextualize", contextualizer.run)
        .add_node("confirm_context", contextualizer.confirm_low_confidence)
        .add_node("supervise", supervisor.run)
        .add_node("plan_query", query_planning.run)
        .add_node("clarify_query", query_planning.clarify)
        .add_node("retrieve_data", structured_retrieval.run)
        .add_node("confirm_coverage", structured_retrieval.confirm_low_coverage)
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
            "plan_query",
            _needs_query_clarification,
            {"clarify_query": "clarify_query", "retrieve_data": "retrieve_data"},
        )
        .add_edge("clarify_query", "retrieve_data")
        .add_conditional_edges(
            "retrieve_data", _needs_coverage_confirmation, {"confirm_coverage": "confirm_coverage", END: END}
        )
        .add_edge("confirm_coverage", END)
        .compile(checkpointer=checkpointer)
    )

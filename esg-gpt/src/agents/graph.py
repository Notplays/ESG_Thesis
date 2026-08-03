"""LangGraph assembly. Reescrito para a arquitetura LLM-first de
tool-calling (substitui o ADR 38, docs/decisions.md; ver o plano em
/home/david/.claude/plans/parsed-forging-tome.md) — o encaminhamento fixo
por question_type/country_scope/indicator_scope deixou de existir. Liga
Contextualizador (inalterado, invariante #5 continua a valer) -> o ciclo
de tool-calling (src/agents/orchestrator.py) -> Verificação -> Relatório.

RECURSION_LIMIT é a guarda contra runaway do grafo (§5.5) — passa-se como
config ao invocar (`config={"recursion_limit": RECURSION_LIMIT, ...}`), não
ao compilar. MAX_TOOL_ITERATIONS (orchestrator.py) é uma guarda adicional,
mais cedo e mais específica: falha para uma resposta degradada honesta em
vez de deixar o LangGraph rebentar com GraphRecursionError.
"""

from langgraph.graph import END, StateGraph

from src.agents import contextualizer, orchestrator, report, verifier
from src.models.state import ESGQueryState

RECURSION_LIMIT = 25


def _needs_context_confirmation(state: ESGQueryState) -> str:
    rewritten = state["rewritten"]
    if rewritten is not None and rewritten.confidence < contextualizer.CONFIDENCE_THRESHOLD:
        return "confirm_context"
    return "agent_step"


def build_graph(checkpointer):
    return (
        StateGraph(ESGQueryState)
        .add_node("contextualize", contextualizer.run)
        .add_node("confirm_context", contextualizer.confirm_low_confidence)
        .add_node("agent_step", orchestrator.agent_step)
        .add_node("execute_tool", orchestrator.execute_tool)
        .add_node("ask_user_to_clarify", orchestrator.ask_user_to_clarify)
        .add_node("verify", verifier.run)
        .add_node("report", report.run)
        .set_entry_point("contextualize")
        .add_conditional_edges(
            "contextualize",
            _needs_context_confirmation,
            {"confirm_context": "confirm_context", "agent_step": "agent_step"},
        )
        .add_edge("confirm_context", "agent_step")
        .add_conditional_edges(
            "agent_step",
            orchestrator.route_after_agent_step,
            {
                "execute_tool": "execute_tool",
                "ask_user_to_clarify": "ask_user_to_clarify",
                "verify": "verify",
            },
        )
        .add_edge("execute_tool", "agent_step")
        .add_edge("ask_user_to_clarify", "agent_step")
        .add_edge("verify", "report")
        .add_edge("report", END)
        .compile(checkpointer=checkpointer)
    )

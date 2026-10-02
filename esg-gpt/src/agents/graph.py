"""LangGraph assembly. Contextualizer -> tool-calling cycle
(src/agents/orchestrator.py) -> Verifier -> Report.

RECURSION_LIMIT guards against a runaway graph — passed as config at
invocation time (`config={"recursion_limit": RECURSION_LIMIT, ...}`), not
at compile time. MAX_TOOL_ITERATIONS (orchestrator.py) is a tighter, earlier
guard: it fails to a degraded answer instead of letting LangGraph raise
GraphRecursionError.
"""

from langgraph.graph import END, StateGraph

from src.agents import contextualizer, orchestrator, report, verifier
from src.models.state import ESGQueryState

# 12 tool iterations x (agent_step + execute_tool) plus contextualize,
# an optional coverage_retry pass, verify and report.
RECURSION_LIMIT = 32


def _needs_context_confirmation(state: ESGQueryState) -> str:
    rewritten = state["rewritten"]
    if rewritten is not None and rewritten.confidence < contextualizer.CONFIDENCE_THRESHOLD:
        return "confirm_context"
    return "agent_step"


def _after_context_confirmation(state: ESGQueryState) -> str:
    # Reject sets terminal_reason and never touches final_answer — ends the
    # turn via report's degraded-message catalog instead of continuing into
    # the tool-calling loop with a message the model itself flagged as
    # likely incomplete without history.
    if state.get("terminal_reason") == "context_rejected":
        return "verify"
    return "agent_step"


def build_graph(checkpointer):
    return (
        StateGraph(ESGQueryState)
        .add_node("contextualize", contextualizer.run)
        .add_node("confirm_context", contextualizer.confirm_low_confidence)
        .add_node("agent_step", orchestrator.agent_step)
        .add_node("execute_tool", orchestrator.execute_tool)
        .add_node("ask_user_to_clarify", orchestrator.ask_user_to_clarify)
        .add_node("coverage_retry", orchestrator.coverage_retry)
        .add_node("calculation_retry", orchestrator.calculation_retry)
        .add_node("search_retry", orchestrator.search_retry)
        .add_node("placeholder_retry", orchestrator.placeholder_retry)
        .add_node("verify", verifier.run)
        .add_node("report", report.run)
        .set_entry_point("contextualize")
        .add_conditional_edges(
            "contextualize",
            _needs_context_confirmation,
            {"confirm_context": "confirm_context", "agent_step": "agent_step"},
        )
        .add_conditional_edges(
            "confirm_context",
            _after_context_confirmation,
            {"agent_step": "agent_step", "verify": "verify"},
        )
        .add_conditional_edges(
            "agent_step",
            orchestrator.route_after_agent_step,
            {
                "execute_tool": "execute_tool",
                "ask_user_to_clarify": "ask_user_to_clarify",
                "coverage_retry": "coverage_retry",
                "calculation_retry": "calculation_retry",
                "search_retry": "search_retry",
                "placeholder_retry": "placeholder_retry",
                "verify": "verify",
            },
        )
        .add_conditional_edges(
            "execute_tool",
            orchestrator.route_after_execute_tool,
            {"ask_user_to_clarify": "ask_user_to_clarify", "agent_step": "agent_step"},
        )
        .add_edge("ask_user_to_clarify", "agent_step")
        .add_edge("coverage_retry", "agent_step")
        .add_edge("calculation_retry", "agent_step")
        .add_edge("search_retry", "agent_step")
        .add_edge("placeholder_retry", "agent_step")
        .add_edge("verify", "report")
        .add_edge("report", END)
        .compile(checkpointer=checkpointer)
    )

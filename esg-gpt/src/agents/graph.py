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

# DERIVADO do cap do orquestrador, e não um número à parte (ADR 213).
#
# Os dois estavam escritos à mão e andaram a par enquanto ninguém mexeu em
# nenhum: 12 iterações x (agent_step + execute_tool) + contextualize + um passo
# de recusa + verify + report = 32. Ao subir o cap para 16 sem mexer aqui, o
# grafo passou a bater primeiro — e NÃO degrada: levanta
# `GraphRecursionError`, que mata o turno com exceção. O docstring do cap
# promete o contrário ("fails to cost_budget_exceeded, never to an unhandled
# runtime error"), e a promessa só se cumpre se o travão do orquestrador bater
# ANTES deste.
#
# Daí a derivação: dois nós por iteração, mais os quatro nós de recusa (uma vez
# cada), mais contextualize/confirm/verify/report, mais folga. Mexer no cap
# volta a ajustar isto sozinho, e um teste fixa a desigualdade.
_NOS_POR_ITERACAO = 2
_NOS_FORA_DO_CICLO = 4  # contextualize, confirm_context, verify, report
# coverage, calculation, search, placeholder, year_field — uma vez cada.
# DERIVADO e não escrito à mão: ao acrescentar a quinta recusa (ADR 216) este
# número ficou para trás, e é exactamente a falha que a ADR 213 documentou com o
# par cap/recursion_limit. Um `len()` não se esquece.
_NOS_DE_RECUSA = len(orchestrator._RECUSAS)
# Do tecto ABSOLUTO e não do cap base: o orçamento escala com o número de
# pedidos (ADR 236), e derivar do base punha o limite do grafo a bater primeiro
# numa pergunta decomposta — exactamente a falha que a ADR 213 documentou.
RECURSION_LIMIT = (
    (orchestrator.MAX_ITERACOES_ABSOLUTO + _NOS_DE_RECUSA) * _NOS_POR_ITERACAO
    + _NOS_FORA_DO_CICLO
    + _NOS_DE_RECUSA
    + 4
)


def _needs_context_confirmation(state: ESGQueryState) -> str:
    # Só uma reescrita que USOU o histórico tem uma inferência a confirmar
    # (invariante #5). Sem histórico, a confiança baixa vem da própria pergunta
    # ("os dados do Congo": qual?), e essa ambiguidade é do resolvedor, que
    # oferece os países. Medido no retido (HQ-01, 2 de 3): confirmava-se a
    # reescrita de uma pergunta de um só turno, e o "não" terminava o turno sem
    # nunca oferecer os dois Congos (ADR 366).
    rewritten = state["rewritten"]
    if (
        rewritten is not None
        and rewritten.used_history
        and rewritten.confidence < contextualizer.CONFIDENCE_THRESHOLD
    ):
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
        .add_node("citation_retry", orchestrator.citation_retry)
        .add_node("placeholder_retry", orchestrator.placeholder_retry)
        .add_node("garbled_answer_retry", orchestrator.garbled_answer_retry)
        .add_node("year_field_retry", orchestrator.year_field_retry)
        .add_node("selection_retry", orchestrator.selection_retry)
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
                "citation_retry": "citation_retry",
                "placeholder_retry": "placeholder_retry",
                "garbled_answer_retry": "garbled_answer_retry",
                "year_field_retry": "year_field_retry",
                "selection_retry": "selection_retry",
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
        .add_edge("citation_retry", "agent_step")
        .add_edge("placeholder_retry", "agent_step")
        .add_edge("garbled_answer_retry", "agent_step")
        .add_edge("year_field_retry", "agent_step")
        .add_edge("selection_retry", "agent_step")
        .add_edge("verify", "report")
        .add_edge("report", END)
        .compile(checkpointer=checkpointer)
    )

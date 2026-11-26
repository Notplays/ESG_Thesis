"""Unit tests for src/agents/graph.py — rewritten for the LLM-first
tool-calling cycle.

Routing collapsed dramatically compared to the old fixed-routing graph:
the only pure routing functions left IN graph.py are
`_needs_context_confirmation` and `_after_context_confirmation`
(Contextualizador confidence gate and its confirm/reject fork); the
tool-calling cycle's own routing (`route_after_agent_step`) now lives in
src/agents/orchestrator.py and is tested in tests/unit/test_orchestrator.py
instead. The real round-trip (compiled graph + checkpointer + mocked
tool-calling LLM) belongs in tests/integration/, not here.
"""

from src.agents import contextualizer, graph
from src.models.contracts import RewrittenQuestion


def _state_with_confidence(confidence: float | None) -> dict:
    rewritten = (
        None
        if confidence is None
        else RewrittenQuestion(standalone_question="x", used_history=True, confidence=confidence)
    )
    return {"rewritten": rewritten}


def test_needs_context_confirmation_below_threshold():
    state = _state_with_confidence(contextualizer.CONFIDENCE_THRESHOLD - 0.01)
    assert graph._needs_context_confirmation(state) == "confirm_context"


def test_needs_context_confirmation_at_or_above_threshold_proceeds():
    state = _state_with_confidence(contextualizer.CONFIDENCE_THRESHOLD)
    assert graph._needs_context_confirmation(state) == "agent_step"


def test_low_confidence_without_history_is_not_confirmed():
    """ADR 366 (HQ-01): uma pergunta de um só turno não tem inferência do
    histórico a confirmar; a ambiguidade do país fica para o resolvedor."""
    rewritten = RewrittenQuestion(
        standalone_question="Dados de emissões do Congo.",
        used_history=False,
        confidence=contextualizer.CONFIDENCE_THRESHOLD - 0.3,
    )
    assert graph._needs_context_confirmation({"rewritten": rewritten}) == "agent_step"


def test_needs_context_confirmation_no_rewrite_yet_proceeds():
    """rewritten=None only happens before contextualize has ever run — the
    real graph always calls contextualize first, so this is defensive,
    not a reachable production path."""
    assert graph._needs_context_confirmation(_state_with_confidence(None)) == "agent_step"


def test_after_context_confirmation_reject_skips_to_verify():
    state = {"terminal_reason": "context_rejected"}
    assert graph._after_context_confirmation(state) == "verify"


def test_after_context_confirmation_confirm_proceeds_to_agent_step():
    state = {"terminal_reason": None}
    assert graph._after_context_confirmation(state) == "agent_step"


def test_build_graph_wires_the_expected_nodes():
    compiled = graph.build_graph(None)
    node_names = set(compiled.get_graph().nodes) - {"__start__", "__end__"}
    assert node_names == {
        "contextualize",
        "confirm_context",
        "agent_step",
        "execute_tool",
        "ask_user_to_clarify",
        "coverage_retry",
        "calculation_retry",
        "search_retry",
        "citation_retry",
        "placeholder_retry",
        # O texto da resposta levou o resto da chamada dentro (ADR 357).
        "garbled_answer_retry",
        "year_field_retry",
        # A recusa que confronta a escolha de "qual deles" com os dados (ADR 267).
        "selection_retry",
        "verify",
        "report",
    }


def test_the_orchestrator_cap_always_trips_before_the_graph_limit():
    """A promessa do cap é degradar, não estourar: "fails to
    cost_budget_exceeded, never to an unhandled runtime error". Ela só se cumpre
    se o travão do orquestrador bater ANTES do limite do grafo.

    Os dois eram números escritos à mão e andaram a par enquanto ninguém mexeu
    em nenhum. Ao subir o cap de 12 para 16 sem mexer no outro, o grafo passou a
    bater primeiro e o turno morreu com `GraphRecursionError` — medido no F-01
    (ADR 213)."""
    from src.agents import orchestrator

    # Pior caso do ciclo: o cap, mais uma volta por cada uma das quatro recusas,
    # a dois nós por volta.
    pior_caso = (orchestrator.MAX_TOOL_ITERATIONS + graph._NOS_DE_RECUSA) * (
        graph._NOS_POR_ITERACAO
    )

    assert pior_caso < graph.RECURSION_LIMIT, (
        "o limite do grafo tem de deixar o cap do orquestrador bater primeiro"
    )


def test_every_refusal_node_is_counted_in_both_budgets():
    """Ao acrescentar a quinta recusa (ADR 216), o `_NOS_DE_RECUSA` do grafo e o
    `_RECUSAS` do orquestrador ficaram para trás — a mesma falha que a ADR 213
    documentou com o par cap/recursion_limit. Este teste conta os NÓS do grafo
    contra a lista, para que a próxima recusa não possa ser esquecida."""
    from src.agents import orchestrator

    compiled = graph.build_graph(None)
    nos = set(compiled.get_graph().nodes)
    nos_de_recusa = {nome for nome in nos if nome.endswith("_retry")}

    # Todo o nó de recusa tem o seu travão: é esta metade que impede esquecer
    # uma recusa nova, e não admite excepções.
    assert {f"{nome}_done" for nome in nos_de_recusa} <= set(orchestrator._RECUSAS)
    # E todo o travão é de um nó, ou está declarado como travão extra de um nó
    # que dispara mais de uma vez por turno — nunca um resto não explicado.
    extra = set(orchestrator._RECUSAS) - {f"{nome}_done" for nome in nos_de_recusa}
    assert extra == set(orchestrator._RECUSAS_SEM_NO_PROPRIO), (
        f"travões sem nó e sem explicação: {extra - orchestrator._RECUSAS_SEM_NO_PROPRIO}. "
        "Cada um custa iterações ao orçamento, e um resto não declarado é a falha "
        "da ADR 216 outra vez."
    )

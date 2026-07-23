"""Unit tests for src/agents/graph.py (Fase 2.9, IMPLEMENTATION_PLAN.md
item 9 — routing + confinamento de histórico).

Routing: as funções de decisão condicional são puras (dict -> str), sem
precisar de grafo nenhum a correr — testadas diretamente aqui. O
round-trip real (grafo compilado + checkpointer + LLM mockado) está em
tests/integration/test_graph.py.

Confinamento de histórico: "história nunca chega ao Supervisor nem aos
agentes de resposta" (src/agents/CLAUDE.md) é um invariante de código,
não de comportamento — a forma mais direta e robusta de o garantir é
verificar que a própria fonte desses módulos nunca referencia
history_window, mesmo mesmo que os testes de comportamento (abaixo,
integration) não mudem se history_window mudar. Mesmo padrão já usado
para o confinamento de HydeRewrite ("Enforced by typing + a dedicated
unit test", src/agents/CLAUDE.md).
"""

import inspect

from langgraph.graph import END

from src.agents import graph, query_planning, structured_retrieval, supervisor


def test_route_after_supervisor_lookup_continues_to_query_planning():
    assert graph._route_after_supervisor({"question_type": "lookup"}) == "plan_query"


def test_route_after_supervisor_off_topic_ends():
    assert graph._route_after_supervisor({"question_type": "off_topic"}) == END


def test_route_after_supervisor_derived_analysis_continues_to_query_planning():
    """ADR 24 — derived_analysis passou a continuar até Structured
    Retrieval (âmbito populacional, ADR 18/20, é sempre classificado como
    derived_analysis). O agente de Análise (Fase 3) que faltava para
    calcular o número derivado continua sem existir; isto só garante que
    os dados chegam até lá."""
    assert graph._route_after_supervisor({"question_type": "derived_analysis"}) == "plan_query"


def test_route_after_supervisor_interpretive_ends():
    assert graph._route_after_supervisor({"question_type": "interpretive"}) == END


def test_needs_query_clarification_true_when_awaiting():
    assert graph._needs_query_clarification({"awaiting_clarification": True}) == "clarify_query"


def test_needs_query_clarification_false_when_resolved():
    assert graph._needs_query_clarification({"awaiting_clarification": False}) == "retrieve_data"


def test_needs_coverage_confirmation_true_when_awaiting():
    state = {"awaiting_clarification": True}
    assert graph._needs_coverage_confirmation(state) == "confirm_coverage"


def test_needs_coverage_confirmation_false_when_resolved():
    assert graph._needs_coverage_confirmation({"awaiting_clarification": False}) == END


def test_needs_context_confirmation_below_threshold():
    rewritten = type("R", (), {"confidence": 0.5})()
    assert graph._needs_context_confirmation({"rewritten": rewritten}) == "confirm_context"


def test_needs_context_confirmation_above_threshold():
    rewritten = type("R", (), {"confidence": 0.95})()
    assert graph._needs_context_confirmation({"rewritten": rewritten}) == "supervise"


def test_supervisor_source_never_references_history_window():
    assert "history_window" not in inspect.getsource(supervisor)


def test_query_planning_source_never_references_history_window():
    assert "history_window" not in inspect.getsource(query_planning)


def test_structured_retrieval_source_never_references_history_window():
    assert "history_window" not in inspect.getsource(structured_retrieval)

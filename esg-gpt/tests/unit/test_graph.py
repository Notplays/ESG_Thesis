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


def _supervised_state(question_type: str, **overrides) -> dict:
    state = {"question_type": question_type, "country_scope": "named", "indicator_scope": "named"}
    state.update(overrides)
    return state


def test_route_after_supervisor_lookup_continues_to_query_planning():
    assert graph._route_after_supervisor(_supervised_state("lookup")) == "plan_query"


def test_route_after_supervisor_off_topic_ends():
    assert graph._route_after_supervisor(_supervised_state("off_topic")) == END


def test_route_after_supervisor_derived_analysis_continues_to_query_planning():
    """ADR 24 — derived_analysis passou a continuar até Structured
    Retrieval (âmbito populacional, ADR 18/20, é sempre classificado como
    derived_analysis). O agente de Análise (Fase 3) que faltava para
    calcular o número derivado continua sem existir; isto só garante que
    os dados chegam até lá."""
    assert graph._route_after_supervisor(_supervised_state("derived_analysis")) == "plan_query"


def test_route_after_supervisor_interpretive_ends():
    assert graph._route_after_supervisor(_supervised_state("interpretive")) == END


def test_route_after_supervisor_system_routes_to_answer_system():
    """ADR 41 — checado ANTES da lógica de lookup/derived_analysis, sem
    olhar a country_scope/indicator_scope (não fazem sentido aqui)."""
    assert graph._route_after_supervisor(_supervised_state("system")) == "answer_system"


def test_route_after_supervisor_explain_previous_routes_to_explain_previous():
    state = _supervised_state("explain_previous")
    assert graph._route_after_supervisor(state) == "explain_previous"


def test_route_after_supervisor_country_scope_all_and_indicator_scope_all_ends():
    """ADR 28 — "dá-me tudo sobre todos" (ADR 18 decisão 1) não tem
    resposta razoável, travado aqui, ANTES de Query Planning correr."""
    state = _supervised_state("derived_analysis", country_scope="all", indicator_scope="all")
    assert graph._route_after_supervisor(state) == END


def test_route_after_supervisor_country_scope_region_and_indicator_scope_all_ends():
    state = _supervised_state(
        "derived_analysis", country_scope="region", indicator_scope="all", region_code="EU"
    )
    assert graph._route_after_supervisor(state) == END


def test_route_after_supervisor_indicator_scope_all_with_named_country_continues():
    state = _supervised_state("derived_analysis", indicator_scope="all")
    assert graph._route_after_supervisor(state) == "plan_query"


def test_route_after_supervisor_indicator_scope_none_with_region_continues():
    """ADR 36 — "que países há na UE" é o único caso válido."""
    state = _supervised_state(
        "lookup", country_scope="region", indicator_scope="none", region_code="EU"
    )
    assert graph._route_after_supervisor(state) == "plan_query"


def test_route_after_supervisor_indicator_scope_none_with_named_country_ends():
    """ADR 36 — "que países é Portugal" não faz sentido, sem resposta
    razoável, mesma lógica do ADR 28 para indicator_scope="all"."""
    state = _supervised_state("lookup", country_scope="named", indicator_scope="none")
    assert graph._route_after_supervisor(state) == END


def test_route_after_supervisor_indicator_scope_none_with_all_countries_ends():
    state = _supervised_state("lookup", country_scope="all", indicator_scope="none")
    assert graph._route_after_supervisor(state) == END


def test_needs_query_clarification_true_when_awaiting():
    assert graph._needs_query_clarification({"awaiting_clarification": True}) == "clarify_query"


def test_needs_query_clarification_false_when_resolved():
    assert graph._needs_query_clarification({"awaiting_clarification": False}) == "retrieve_data"


def test_clarification_resolved_continues_when_query_plan_set():
    assert graph._clarification_resolved({"query_plan": object()}) == "retrieve_data"


def test_clarification_resolved_ends_when_declined():
    """ADR 33 — query_plan=None depois de clarify_query só acontece
    quando o utilizador escolheu "nenhuma destas" (ClarificationDeclined
    apanhado em query_planning.clarify); sem isto, Structured Retrieval
    rebentava."""
    assert graph._clarification_resolved({"query_plan": None}) == END


def test_needs_coverage_confirmation_true_when_awaiting():
    state = {"awaiting_clarification": True}
    assert graph._needs_coverage_confirmation(state) == "confirm_coverage"


def test_needs_coverage_confirmation_false_when_resolved_defers_to_route_after_data():
    """ADR 39 — quando não está a aguardar clarificação, a decisão passa
    para _route_after_data (mesma função usada depois de confirm_coverage)
    em vez de terminar sempre em END."""
    state = {
        "awaiting_clarification": False,
        "question_type": "lookup",
        "fallback_level": "none",
    }
    assert graph._needs_coverage_confirmation(state) == END


def test_route_after_data_lookup_ends():
    state = {"question_type": "lookup", "fallback_level": "none"}
    assert graph._route_after_data(state) == END


def test_route_after_data_derived_analysis_no_answer_ends():
    """coverage_ratio==0.0 (ou clarificação resolvida como "refine") não
    deixa nada para o Agente de Análise calcular."""
    state = {"question_type": "derived_analysis", "fallback_level": "no_answer"}
    assert graph._route_after_data(state) == END


def test_route_after_data_derived_analysis_with_data_continues_to_analysis():
    state = {"question_type": "derived_analysis", "fallback_level": "none"}
    assert graph._route_after_data(state) == "analyze_data"


def test_route_after_data_derived_analysis_partial_data_continues_to_analysis():
    state = {"question_type": "derived_analysis", "fallback_level": "partial"}
    assert graph._route_after_data(state) == "analyze_data"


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

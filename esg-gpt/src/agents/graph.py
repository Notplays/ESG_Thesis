"""LangGraph assembly. Fase 2.9 (IMPLEMENTATION_PLAN.md — item 9, testes
de routing/confinamento de histórico, depende disto existir).

Liga Contextualizador → Supervisor → Planeamento de Query → Recuperação
Estruturada (ADR 22 — Fase 2.11, o agente que faltava desde a Fase 2).
question_type in (lookup, derived_analysis) continuam para Planeamento;
interpretive ainda não tem agente a jusante (Contexto RAG, Fase 4);
off_topic termina logo no Supervisor (ADR 11/14).

ADR 24: derived_analysis passou a continuar até Structured Retrieval
também — antes só "lookup" continuava, o que tornava TODO o âmbito
populacional (ADR 18/20, classificado como derived_analysis pelo
Supervisor) inatingível, mesmo com o agente já construído. O agente de
Análise (Fase 3) que faltava para calcular o número derivado em si
continua sem existir — esta mudança só garante que os dados chegam até
lá, não que o cálculo final já é feito.

ADR 28: country_scope!="named" (all/region) combinado com
indicator_scope="all" ("dá-me tudo sobre todos") não tem resposta
razoável (ADR 18 decisão 1) — travado aqui, ANTES de Query Planning
correr, mesma lógica de "parar cedo" que off_topic já usa no Supervisor.
Não usa o mecanismo de ClarificationRequest/interrupt() (embora
"topic_broad" já exista como tipo) porque não há nada para retomar — é
uma paragem definitiva, não uma pergunta ao utilizador, e não há ainda
nenhum agente a jusante (Report, Fase 5/6) que consuma essa distinção
mesmo para off_topic; reabrir isto fica para quando esse agente existir.

ADR 33: clarify_query -> retrieve_data deixou de ser uma aresta
incondicional — query_planning.clarify() pode devolver query_plan=None
quando o utilizador escolhe "nenhuma destas" (ADR 33, ClarificationDeclined
apanhado lá dentro); sem esta mudança, Structured Retrieval rebentava
(query_plan=None não é um estado que saiba tratar).

ADR 36: indicator_scope="none" ("que países há na UE") só faz sentido
com country_scope="region" (QueryPlan já rejeita a combinação contrária
no seu model_validator) — travado aqui, mesma lógica/mesmo motivo do
ADR 28 para indicator_scope="all", para nunca deixar essa combinação
chegar a Query Planning e rebentar o validador sem tratamento.

ADR 39: retrieve_data/confirm_coverage já não terminam sempre em END —
question_type="derived_analysis" com fallback_level!="no_answer" segue
para analyze_data (Agente de Análise, Fase 3.2, o que faltava desde a
ADR 24). fallback_level="no_answer" (coverage_ratio==0.0, ou clarificação
de baixa cobertura resolvida como "refine") continua a ir direto a END —
não há nada para o Agente de Análise calcular sobre dados vazios.
question_type="lookup" continua sem agente a jusante (Report, Fase 5/6),
por isso _route_after_data também termina em END nesse caso, mesmo com
dados presentes. A mesma função de routing serve as DUAS saídas de
retrieve_data (direta e via confirm_coverage) — antes só a direta tinha
qualquer lógica condicional, a de confirm_coverage ia sempre para END,
o que tornava "proceed" numa clarificação de baixa cobertura um beco sem
saída para derived_analysis mesmo depois desta mudança existir.

ADR 41: "system"/"explain_previous" são nós terminais a partir do
Supervisor, mesmo padrão do off_topic — sem Query Planning/Structured
Retrieval/Análise, checados ANTES da lógica de lookup/derived_analysis
em _route_after_supervisor (não interagem com country_scope/
indicator_scope, que só fazem sentido para as outras duas categorias).

RECURSION_LIMIT é a guarda contra runaway do grafo (§5.5) — passa-se
como config ao invocar (`config={"recursion_limit": RECURSION_LIMIT, ...}`),
não ao compilar (o LangGraph não aceita isto em `.compile()`).
"""

from langgraph.graph import END, StateGraph

from src.agents import (
    analysis,
    contextualizer,
    explain_previous,
    query_planning,
    structured_retrieval,
    supervisor,
    system,
)
from src.models.state import ESGQueryState

RECURSION_LIMIT = 25


def _needs_context_confirmation(state: ESGQueryState) -> str:
    rewritten = state["rewritten"]
    if rewritten is not None and rewritten.confidence < contextualizer.CONFIDENCE_THRESHOLD:
        return "confirm_context"
    return "supervise"


def _route_after_supervisor(state: ESGQueryState) -> str:
    if state["question_type"] == "system":
        return "answer_system"
    if state["question_type"] == "explain_previous":
        return "explain_previous"
    if state["question_type"] not in ("lookup", "derived_analysis"):
        return END
    if state["country_scope"] != "named" and state["indicator_scope"] == "all":
        return END
    if state["indicator_scope"] == "none" and state["country_scope"] != "region":
        return END
    return "plan_query"


def _needs_query_clarification(state: ESGQueryState) -> str:
    return "clarify_query" if state["awaiting_clarification"] else "retrieve_data"


def _clarification_resolved(state: ESGQueryState) -> str:
    return "retrieve_data" if state["query_plan"] is not None else END


def _route_after_data(state: ESGQueryState) -> str:
    if state["question_type"] != "derived_analysis":
        return END
    if state["fallback_level"] == "no_answer":
        return END
    return "analyze_data"


def _needs_coverage_confirmation(state: ESGQueryState) -> str:
    if state["awaiting_clarification"]:
        return "confirm_coverage"
    return _route_after_data(state)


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
        .add_node("analyze_data", analysis.run)
        .add_node("answer_system", system.run)
        .add_node("explain_previous", explain_previous.run)
        .set_entry_point("contextualize")
        .add_conditional_edges(
            "contextualize",
            _needs_context_confirmation,
            {"confirm_context": "confirm_context", "supervise": "supervise"},
        )
        .add_edge("confirm_context", "supervise")
        .add_conditional_edges(
            "supervise",
            _route_after_supervisor,
            {
                "plan_query": "plan_query",
                "answer_system": "answer_system",
                "explain_previous": "explain_previous",
                END: END,
            },
        )
        .add_edge("answer_system", END)
        .add_edge("explain_previous", END)
        .add_conditional_edges(
            "plan_query",
            _needs_query_clarification,
            {"clarify_query": "clarify_query", "retrieve_data": "retrieve_data"},
        )
        .add_conditional_edges(
            "clarify_query",
            _clarification_resolved,
            {"retrieve_data": "retrieve_data", END: END},
        )
        .add_conditional_edges(
            "retrieve_data",
            _needs_coverage_confirmation,
            {"confirm_coverage": "confirm_coverage", "analyze_data": "analyze_data", END: END},
        )
        .add_conditional_edges(
            "confirm_coverage",
            _route_after_data,
            {"analyze_data": "analyze_data", END: END},
        )
        .add_edge("analyze_data", END)
        .compile(checkpointer=checkpointer)
    )

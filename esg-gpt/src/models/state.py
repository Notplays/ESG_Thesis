"""Shared LangGraph state. Fase 2.1 (IMPLEMENTATION_PLAN.md), proposta §6.

Reescrito para a arquitetura LLM-first de tool-calling nativo (ver ADR que
substitui o ADR 38, docs/decisions.md, e o plano em
/home/david/.claude/plans/parsed-forging-tome.md) — substitui por completo o
esquema fixo de campos que o Supervisor/grafo estático produziam
(question_type/country_scope/indicator_scope/year/query_plan/raw_data/...).
Esses campos deixaram de ter produtor: um LLM decide, chamada a chamada, que
ferramenta determinística invocar, e o resultado de cada chamada vive em
`tool_call_results`, não num campo próprio por forma de dado.

Não importar agentes daqui; só o inverso.
"""

from typing import Literal, TypedDict

from src.models.contracts import (
    ClarificationRequest,
    LineageEntry,
    RewrittenQuestion,
    Turn,
    VerificationReport,
)


class ESGQueryState(TypedDict):
    # entrada e identidade
    raw_message: str
    thread_id: str
    trace_id: str
    user_sub: str  # user_id lógico da API key validada (§5.3, ADR 3)

    # contextualização (§5.18) — corre ANTES do ciclo do agente, inalterado
    # pela mudança de arquitetura (invariante #5: histórico de thread nunca
    # entra no ciclo de tool-calling, só a pergunta já reescrita alimenta a
    # primeira mensagem de `messages`).
    history_window: list[Turn] | None
    rewritten: RewrittenQuestion | None
    clarification: ClarificationRequest | None
    awaiting_clarification: bool

    # ciclo de tool-calling (src/agents/orchestrator.py) — histórico no
    # formato nativo da API (system/user/assistant-com-tool_calls/tool),
    # semeado só com rewritten.standalone_question, nunca com history_window.
    messages: list[dict]
    iteration_count: int
    # A chamada de ferramenta que agent_step acabou de decidir, ainda por
    # despachar — None quando o ciclo terminou (submit_final_answer já
    # consumido em final_answer/cited_values, ou uma degradação: sem
    # tool_call, timeout, ou MAX_TOOL_ITERATIONS excedido). É o que a
    # função de routing em graph.py lê para escolher execute_tool vs.
    # ask_user_to_clarify vs. seguir para verify.
    pending_tool_call: dict | None
    # Registo do lado do SERVIDOR: tool_call_id -> conteúdo REAL devolvido
    # por essa chamada (nunca o que o LLM re-escreve na mensagem "tool").
    # verifier.py compara cada valor citado em cited_values contra ISTO,
    # nunca contra o texto que o LLM produziu — confirmado ao vivo
    # (src/tools/llm_agent.py) que nenhum dos dois fornecedores ecoa de
    # volta o tool_call_id exato quando pedido para citar a origem depois.
    tool_call_results: dict[str, dict]
    # (nome da ferramenta, argumentos canonicalizados) -> tool_call_id da
    # PRIMEIRA vez que essa combinação exata foi chamada nesta conversa —
    # deteta repetição sem depender do LLM perceber sozinho que já pediu
    # o mesmo. execute_tool (orchestrator.py) reaproveita o resultado já
    # guardado em vez de repetir a chamada real, e avisa o agente disso.
    tool_call_signatures: dict[str, str]
    # Códigos de indicador devolvidos por uma chamada REAL a
    # resolve_indicators_in_question nesta conversa — fetch_indicator_data
    # (src/agents/tools_registry.py) rejeita qualquer indicator_code fora
    # deste conjunto. Confirmado ao vivo que o modelo inventa códigos
    # plausíveis mas errados (EN.ATM.CO2E.KT em vez de EN.ATM.CO2E.PC) a
    # partir da própria memória quando tem oportunidade de escrever um
    # código livremente.
    resolved_indicator_codes: list[str]

    # saída do agente
    # ADR 51 (docs/decisions.md) — porquê o ciclo desistiu ANTES da LLM
    # escrever alguma coisa (cost_budget_exceeded/llm_timeout/no_tool_call),
    # preenchido por quem gera a degradação (agent_step) em vez de report.py
    # reconsultar o audit log. Só relevante quando final_answer é None —
    # nos outros casos (uma ferramenta falhou mas a LLM já viu o erro e
    # explicou-o na própria resposta) não há nada a catalogar aqui, a
    # LLM já o fez em prosa.
    terminal_reason: str | None
    final_answer: str | None
    # Valores numéricos citados pelo próprio submit_final_answer, ANTES da
    # verificação — verifier.py lê isto, nunca reescreve final_answer
    # diretamente sem primeiro comparar contra tool_call_results.
    cited_values: list[dict] | None
    verification: VerificationReport | None
    answer_lineage: list[LineageEntry] | None

    # operação
    fallback_level: Literal["none", "partial", "no_answer"]
    prompt_versions: dict[str, str]
    token_usage: dict[str, int]
    status: Literal[
        "pending",
        "verified",
        "delivered_low_confidence",
        "completed",
        "degraded",
    ]

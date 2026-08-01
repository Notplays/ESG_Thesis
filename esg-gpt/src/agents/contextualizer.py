"""Contextualizer. Fase 2.4 (IMPLEMENTATION_PLAN.md), proposta §5.18, §6.0.

Corre antes do Supervisor quando a thread tem histórico. history_window
(token-capped ~2000) só é lido AQUI — nunca chega ao Supervisor nem aos
agentes de resposta (teste dedicado, item 9 do plano). used_history=True →
interpretation_note exibida na resposta; confiança <0.75 → confirmação via
clarificação retomável (interrupt()).

DOIS nós, não um: `run` faz a chamada LLM, `confirm_low_confidence` faz o
interrupt(). Confirmado ao vivo (src/tools/checkpointer.py) que o corpo de
um nó LangGraph reexecuta INTEIRO quando o grafo retoma de um interrupt()
— se a chamada LLM estivesse no mesmo nó, repetir-se-ia a cada retoma
(custo e não-determinismo). graph.py liga `run` -> (condicional: confiança
<0.75) -> `confirm_low_confidence`, quando o grafo real existir.

Cap de histórico por heurística de caracteres (~4 chars/token), não por
tokenizer — como em src/tools/llm.py, o objetivo aqui é só limitar o
crescimento do prompt enviado, não contar tokens com exatidão (isso vem de
response.usage, depois de chamar a API).
"""

import logging

from langgraph.types import interrupt

from src.agents.clarification import (
    record_clarification_chosen,
    record_clarification_offered,
)
from src.api.db import get_session_factory
from src.models.contracts import ClarificationOption, ClarificationRequest, RewrittenQuestion, Turn
from src.models.db import AuditLog
from src.models.state import ESGQueryState
from src.tools import llm, prompts

logger = logging.getLogger(__name__)

PROMPT_NAME = "contextualizer_rewrite"
CONFIDENCE_THRESHOLD = 0.75
HISTORY_TOKEN_BUDGET = 2000
_CHARS_PER_TOKEN_ESTIMATE = 4


def _cap_history(history: list[Turn]) -> list[Turn]:
    """Mantém os turnos mais recentes dentro do orçamento aproximado de
    ~2000 tokens (§5.18), descartando os mais antigos primeiro. O turno
    mais recente é sempre mantido, mesmo que sozinho exceda o orçamento."""
    budget_chars = HISTORY_TOKEN_BUDGET * _CHARS_PER_TOKEN_ESTIMATE
    kept: list[Turn] = []
    used = 0
    for turn in reversed(history):
        cost = len(turn.content)
        if used + cost > budget_chars and kept:
            break
        kept.append(turn)
        used += cost
    kept.reverse()
    return kept


def _format_history(history: list[Turn]) -> str:
    return "\n".join(f"{turn.role}: {turn.content}" for turn in history)


async def _record_audit_event(trace_id: str, event_type: str, details: dict) -> None:
    session_factory = get_session_factory()
    async with session_factory() as session, session.begin():
        session.add(AuditLog(trace_id=trace_id, event_type=event_type, details=details))
    logger.info(event_type, extra={"trace_id": trace_id})


async def run(state: ESGQueryState) -> ESGQueryState:
    history = state.get("history_window")
    if not history:
        rewritten = RewrittenQuestion(
            standalone_question=state["raw_message"],
            used_history=False,
            confidence=1.0,
            interpretation_note=None,
        )
        return {**state, "rewritten": rewritten}

    capped = _cap_history(history)
    loaded = await prompts.get_active_prompt(PROMPT_NAME)
    prompt = loaded.template.format(
        history=_format_history(capped), new_message=state["raw_message"]
    )
    prompt_version = f"{loaded.name}:{loaded.version}"

    try:
        completion = await llm.complete(
            prompt, response_model=RewrittenQuestion, prompt_version=prompt_version
        )
    except TimeoutError as exc:
        # ADR 50 — degrada para a mesma forma do caminho sem histórico:
        # usa a mensagem crua, nunca finge que contextualizou. confidence=1.0
        # (não <0.75) de propósito — confirm_low_confidence pediria para
        # confirmar "quiseste dizer: [a própria mensagem crua]?", redundante
        # já que standalone_question já É a mensagem original verbatim.
        # Aviso explícito fica em interpretation_note (invariante #5), para
        # log/auditoria mesmo sem display automático (só mostrado quando
        # used_history=True, que aqui é False de propósito — não usou).
        logger.error("contextualizer_llm_timeout", extra={"trace_id": state["trace_id"]})
        await _record_audit_event(state["trace_id"], "llm_timeout", {"error": str(exc)})
        rewritten = RewrittenQuestion(
            standalone_question=state["raw_message"],
            used_history=False,
            confidence=1.0,
            interpretation_note=(
                "Falha ao contactar o LLM; a pergunta não foi contextualizada com o histórico."
            ),
        )
        return {
            **state,
            "rewritten": rewritten,
            "prompt_versions": {**state["prompt_versions"], "contextualizer": prompt_version},
        }

    return {
        **state,
        "rewritten": completion.parsed,
        "prompt_versions": {**state["prompt_versions"], "contextualizer": prompt_version},
        "token_usage": {
            **state["token_usage"],
            "contextualizer": state["token_usage"].get("contextualizer", 0)
            + completion.token_usage["total_tokens"],
        },
    }


async def confirm_low_confidence(state: ESGQueryState) -> ESGQueryState:
    """Só deve ser alcançado (edge condicional em graph.py) quando
    state["rewritten"].confidence < CONFIDENCE_THRESHOLD. rejeitar =
    fallback seguro: usa a mensagem crua, tal como o caminho sem
    histórico — nunca "responde bem à pergunta errada" silenciosamente."""
    rewritten = state["rewritten"]
    if rewritten is None:
        raise ValueError("confirm_low_confidence called before run() populated state['rewritten']")

    clarification = ClarificationRequest(
        type="context_confirmation",
        options=[
            ClarificationOption(
                value="confirm", label=f"Sim, queres dizer: {rewritten.standalone_question}"
            ),
            ClarificationOption(value="reject", label="Não, é uma pergunta diferente"),
        ],
        trace_id=state["trace_id"],
    )

    await record_clarification_offered(state["trace_id"], state["thread_id"], clarification)
    resumed_value = interrupt(clarification.model_dump())
    await record_clarification_chosen(state["trace_id"], state["thread_id"], resumed_value)

    if resumed_value == "confirm":
        final = rewritten
    else:
        final = RewrittenQuestion(
            standalone_question=state["raw_message"],
            used_history=False,
            confidence=1.0,
            interpretation_note=None,
        )

    return {**state, "rewritten": final, "clarification": None, "awaiting_clarification": False}

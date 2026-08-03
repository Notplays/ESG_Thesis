"""Supervisor / router. Fase 2.8 (IMPLEMENTATION_PLAN.md), proposta §6.1.

Classifica question_type em lookup | derived_analysis | interpretive |
off_topic e regista prompt_versions/token_usage. lookup NÃO passa pelo
RAG — API direta + verificação determinística.

"off_topic" não estava na proposta original (ADR 11/12, docs/
decisions.md) — extensão para recusar perguntas fora do domínio ESG de
forma limpa (ex.: "dá-me uma receita de lasanha"), ANTES de gastar
recursos a tentar resolver indicador/país para algo que não é ESG.
Verificado ao vivo, antes desta implementação, que essas perguntas caíam
na cascata de Query Planning e produziam clarificações sem sentido.

Não é um agente de dois nós como Contextualizador/Query Planning — não
há sinal de confiança nem interrupt() aqui (§6.9 não lista um threshold
para o Supervisor); a classificação é direta, um único nó.

Não despacha diretamente para outros agentes — isso é responsabilidade
do grafo (graph.py, ainda não existe), que decide o próximo nó a partir
de state["question_type"]; Supervisor só classifica.

derived_analysis cobre cálculo sobre o MESMO indicador — entre anos de
um país, entre vários países, ou ambos (ex.: média de CO2 per capita
entre 5 países) — nunca entre indicadores diferentes (unidades/
metodologias diferentes, não comparáveis). QueryPlan (ADR 12) já suporta
múltiplos países para o mesmo indicador, o que alimenta bem este caso.
"""

import logging

from src.api.db import get_session_factory
from src.models.contracts import SupervisorDecision
from src.models.db import AuditLog
from src.models.state import ESGQueryState
from src.tools import llm, prompts, regions

logger = logging.getLogger(__name__)

PROMPT_NAME = "supervisor_classify"


def _format_regions() -> str:
    return "\n".join(
        f'  - "{code}": {name} ({name_pt})' for code, name, name_pt in regions.available_regions()
    )


def _is_scope_dead_end(decision: SupervisorDecision) -> bool:
    """Fix às guardas do ADR 28/36 — `_route_after_supervisor` (graph.py)
    já reconhece estas duas combinações como sem resposta razoável e
    termina em END, mas routing é uma função pura (só devolve o próximo
    nó, nunca muda estado) — sem isto, fallback_level ficava no default
    "none" e o utilizador via um silêncio total em vez de uma admissão
    honesta (confirmado ao vivo, "Rank all countries by ESG performance").
    ADR 28: "dá-me tudo sobre todos" (indicator_scope="all" sem país
    nomeado) não tem resposta razoável. ADR 36: indicator_scope="none"
    só faz sentido com country_scope="region" (composição de um grupo)."""
    if decision.country_scope != "named" and decision.indicator_scope == "all":
        return True
    return decision.indicator_scope == "none" and decision.country_scope != "region"


async def _record_audit_event(trace_id: str, event_type: str, details: dict) -> None:
    session_factory = get_session_factory()
    async with session_factory() as session, session.begin():
        session.add(AuditLog(trace_id=trace_id, event_type=event_type, details=details))
    logger.info(event_type, extra={"trace_id": trace_id})


async def run(state: ESGQueryState) -> ESGQueryState:
    question = state["rewritten"].standalone_question

    loaded = await prompts.get_active_prompt(PROMPT_NAME)
    prompt = loaded.template.format(question=question, regions=_format_regions())
    prompt_version = f"{loaded.name}:{loaded.version}"

    try:
        completion = await llm.complete(
            prompt, response_model=SupervisorDecision, prompt_version=prompt_version
        )
    except TimeoutError as exc:
        # ADR 50 — sem classificação, nada para rotear. Reaproveita a
        # terminação já segura de "off_topic" em _route_after_supervisor
        # (graph.py) em vez de inventar uma rota nova; o event_type
        # "llm_timeout" no audit log é que regista o motivo real, não
        # confundir com uma recusa genuína de âmbito.
        logger.error("supervisor_llm_timeout", extra={"trace_id": state["trace_id"]})
        await _record_audit_event(state["trace_id"], "llm_timeout", {"error": str(exc)})
        return {
            **state,
            "question_type": "off_topic",
            "fallback_level": "no_answer",
            "prompt_versions": {**state["prompt_versions"], "supervisor": prompt_version},
        }
    decision = completion.parsed

    logger.info(
        "supervisor_classified",
        extra={
            "question_type": decision.question_type,
            "country_scope": decision.country_scope,
            "indicator_scope": decision.indicator_scope,
            "region_code": decision.region_code,
            "year": decision.year,
            "year_range_start": decision.year_range_start,
            "year_range_end": decision.year_range_end,
            "reason": decision.reason,
        },
    )

    # ADR 28/36 — só se aplica a lookup/derived_analysis: para as outras
    # categorias, _route_after_supervisor já termina em END por um motivo
    # diferente (system/explain_previous/interpretive/off_topic), que não
    # é "sem resposta razoável" e não deve ser marcado como tal.
    fallback_level = state["fallback_level"]
    if decision.question_type in ("lookup", "derived_analysis") and _is_scope_dead_end(decision):
        logger.info(
            "supervisor_scope_dead_end",
            extra={
                "trace_id": state["trace_id"],
                "country_scope": decision.country_scope,
                "indicator_scope": decision.indicator_scope,
            },
        )
        fallback_level = "no_answer"

    return {
        **state,
        "question_type": decision.question_type,
        "country_scope": decision.country_scope,
        "indicator_scope": decision.indicator_scope,
        "region_code": decision.region_code,
        "region_exclusion_hint": decision.region_exclusion_hint,
        "year": decision.year,
        "year_range_start": decision.year_range_start,
        "year_range_end": decision.year_range_end,
        "fallback_level": fallback_level,
        "prompt_versions": {**state["prompt_versions"], "supervisor": prompt_version},
        "token_usage": {
            **state["token_usage"],
            "supervisor": state["token_usage"].get("supervisor", 0)
            + completion.token_usage["total_tokens"],
        },
    }

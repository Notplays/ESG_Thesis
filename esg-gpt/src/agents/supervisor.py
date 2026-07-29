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

from src.models.contracts import SupervisorDecision
from src.models.state import ESGQueryState
from src.tools import llm, prompts, regions

logger = logging.getLogger(__name__)

PROMPT_NAME = "supervisor_classify"


def _format_regions() -> str:
    return "\n".join(
        f'  - "{code}": {name} ({name_pt})' for code, name, name_pt in regions.available_regions()
    )


async def run(state: ESGQueryState) -> ESGQueryState:
    question = state["rewritten"].standalone_question

    loaded = await prompts.get_active_prompt(PROMPT_NAME)
    prompt = loaded.template.format(question=question, regions=_format_regions())
    prompt_version = f"{loaded.name}:{loaded.version}"

    completion = await llm.complete(
        prompt, response_model=SupervisorDecision, prompt_version=prompt_version
    )
    decision = completion.parsed

    logger.info(
        "supervisor_classified",
        extra={
            "question_type": decision.question_type,
            "country_scope": decision.country_scope,
            "indicator_scope": decision.indicator_scope,
            "region_code": decision.region_code,
            "year": decision.year,
            "reason": decision.reason,
        },
    )

    return {
        **state,
        "question_type": decision.question_type,
        "country_scope": decision.country_scope,
        "indicator_scope": decision.indicator_scope,
        "region_code": decision.region_code,
        "region_exclusion_hint": decision.region_exclusion_hint,
        "year": decision.year,
        "prompt_versions": {**state["prompt_versions"], "supervisor": prompt_version},
        "token_usage": {
            **state["token_usage"],
            "supervisor": state["token_usage"].get("supervisor", 0)
            + completion.token_usage["total_tokens"],
        },
    }

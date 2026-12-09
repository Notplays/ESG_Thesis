"""O juiz de fundamentação, partilhado pelo sistema e pela avaliação (ADRs 370, 373).

Um só juiz, com um só prompt (`grounding_judge`, validado em 1.1.0 contra rótulos
revistos pelo David, κ = 0,74). A avaliação (`evals/juiz_fundamentacao.py`) e a
verificação por frase do sistema (`sentence_check.py`) chamam AQUI, para que o
juiz que decide o que sai seja exactamente o que foi validado.
"""

import logging
import os

from src.models.contracts import SentenceVerdicts
from src.tools import llm, prompts

logger = logging.getLogger(__name__)

PROMPT_NAME = "grounding_judge"
ROTULOS = ("supported", "partially_supported", "not_supported", "no_claim", "meta")
# `minimal` desde o ADR 418 (decisão do David, pela latência): na amostra com
# rótulo humano, p90 de 7,1 s para 3,6 s, apanha 13-14 de 14 frases más (12 com
# `low`) e mantém 5 de 7 boas (6 com `low`). A validação original foi em `low`;
# `GROUNDING_JUDGE_REASONING_EFFORT=low` repõe-no.
REASONING_EFFORT = os.environ.get("GROUNDING_JUDGE_REASONING_EFFORT", "minimal").strip()


def _numerados(textos: list[str]) -> str:
    return "\n\n".join(f"[{i}] {t}" for i, t in enumerate(textos, start=1))


async def julgar(frases: list[str], excertos: list[str]) -> list[dict]:
    """Um veredicto por frase, na ordem das frases.

    Uma frase sem veredicto (o modelo saltou-a, ou repetiu um número) fica com
    `label: None` em vez de um rótulo inventado: uma lacuna do juiz não pode
    contar como sustentada nem como não sustentada."""
    carregado = await prompts.get_active_prompt(PROMPT_NAME)
    prompt = carregado.template.format(excerpts=_numerados(excertos), sentences=_numerados(frases))
    completion = await llm.complete(
        prompt,
        response_model=SentenceVerdicts,
        prompt_version=f"{carregado.name}:{carregado.version}",
        reasoning_effort=REASONING_EFFORT,
    )
    por_numero = {}
    for v in completion.parsed.verdicts:
        por_numero.setdefault(v.sentence, v)
    return [
        {
            "sentence": frase,
            "label": v.label if (v := por_numero.get(i)) else None,
            "excerpt": v.excerpt if v else None,
            "reason": v.reason if v else "",
            "supported_text": v.supported_text if v else None,
            # Coerentes com o rótulo, aconteça o que acontecer no texto do juiz:
            # nunca mais sustentadas do que afirmações.
            "claims": v.claims if v else 0,
            "supported_claims": min(v.supported_claims, v.claims) if v else 0,
        }
        for i, frase in enumerate(frases, start=1)
    ]

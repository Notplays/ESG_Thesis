"""O juiz de fundamentação, partilhado pelo sistema e pela avaliação (ADRs 370, 373).

Um só juiz, com um só prompt (`grounding_judge`, validado em 1.1.0 contra rótulos
revistos pelo David, κ = 0,74). A avaliação (`evals/juiz_fundamentacao.py`) e a
verificação por frase do sistema (`sentence_check.py`) chamam AQUI, para que o
juiz que decide o que sai seja exactamente o que foi validado.
"""

import logging
import os

from src.models.contracts import RewrittenSentences, SentenceVerdicts
from src.tools import llm, prompts

logger = logging.getLogger(__name__)

PROMPT_NAME = "grounding_judge"
REWRITE_PROMPT_NAME = "supported_rewrite"
ROTULOS = ("supported", "partially_supported", "not_supported", "no_claim")
# Julgar e reescrever frases curtas é mecânico; o esforço baixo é o da validação.
REASONING_EFFORT = os.environ.get("GROUNDING_JUDGE_REASONING_EFFORT", "low").strip()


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
        }
        for i, frase in enumerate(frases, start=1)
    ]


async def reescrever(parciais: list[dict], excertos: list[str]) -> list[str | None]:
    """Cada frase parcial reescrita só com o que os excertos sustentam.

    `parciais`: {"sentence": texto, "reason": o que o juiz disse que falta}. Devolve
    um texto por frase, na mesma ordem; "" quando nada da frase tem suporte, e
    None quando o modelo não a devolveu (fica por reescrever, e sai)."""
    carregado = await prompts.get_active_prompt(REWRITE_PROMPT_NAME)
    itens = [f"{p['sentence']}\n   (unsupported: {p['reason']})" for p in parciais]
    prompt = carregado.template.format(excerpts=_numerados(excertos), sentences=_numerados(itens))
    completion = await llm.complete(
        prompt,
        response_model=RewrittenSentences,
        prompt_version=f"{carregado.name}:{carregado.version}",
        reasoning_effort=REASONING_EFFORT,
    )
    por_numero = {}
    for r in completion.parsed.sentences:
        por_numero.setdefault(r.sentence, r.text)
    return [por_numero.get(i) for i in range(1, len(parciais) + 1)]

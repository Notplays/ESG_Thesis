"""O juiz de fundamentação, partilhado pelo sistema e pela avaliação (ADRs 370, 373).

Um só juiz, com um só prompt (`grounding_judge`, validado em 1.1.0 contra rótulos
revistos pelo David, κ = 0,74). A avaliação (`evals/juiz_fundamentacao.py`) e a
verificação por frase do sistema (`sentence_check.py`) chamam AQUI, para que o
juiz que decide o que sai seja exactamente o que foi validado.
"""

import asyncio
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


# Frases por chamada, as chamadas em paralelo (2026-12-09). O tempo do juiz é o
# que ele ESCREVE (~100 tokens/s: 1126 tokens, 10,8 s numa resposta real), não o
# que lê; partido em grupos, cada chamada escreve uma parte e a latência é a do
# grupo mais lento. Mesmo prompt, mesmo modelo, mesmo esforço: cada frase
# continua julgada contra TODOS os excertos. 0 = uma chamada só.
#
# Medido em 12 respostas reais (102 frases): uma chamada, mediana 6,5 s e máximo
# 10,4 s; grupos de 5, 4,5 s e 7,2 s. Rótulos iguais aos da chamada única em 88 %
# das frases, contra 92 % entre duas chamadas únicas (a variação do próprio juiz).
# Grupos de 3 davam a mesma latência e mais deriva (81 %, mais parciais).
FRASES_POR_CHAMADA = int(os.environ.get("GROUNDING_JUDGE_SENTENCES_PER_CALL", "5"))


def _numerados(textos: list[str]) -> str:
    return "\n\n".join(f"[{i}] {t}" for i, t in enumerate(textos, start=1))


async def julgar(
    frases: list[str], excertos: list[str], *, por_chamada: int | None = None
) -> list[dict]:
    """Um veredicto por frase, na ordem das frases.

    Uma frase sem veredicto (o modelo saltou-a, ou repetiu um número) fica com
    `label: None` em vez de um rótulo inventado: uma lacuna do juiz não pode
    contar como sustentada nem como não sustentada.

    Com mais frases do que `FRASES_POR_CHAMADA`, os grupos são julgados em
    paralelo; uma falha em qualquer grupo levanta, como a chamada única."""
    n = FRASES_POR_CHAMADA if por_chamada is None else por_chamada
    if n <= 0 or len(frases) <= n:
        return await _julgar_grupo(frases, excertos)
    grupos = [frases[i : i + n] for i in range(0, len(frases), n)]
    julgados = await asyncio.gather(*(_julgar_grupo(g, excertos) for g in grupos))
    return [v for grupo in julgados for v in grupo]


async def _julgar_grupo(frases: list[str], excertos: list[str]) -> list[dict]:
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

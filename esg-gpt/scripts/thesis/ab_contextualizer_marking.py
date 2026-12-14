"""A/B do prompt 2.3.0 do Contextualizador, no eixo em que ELE age (ADR 176).

A medição da ADR 143 comparou o efeito a JUSANTE — o modelo usar a
`compare_indicator_coverage` em vez de clarificar — e deu p≈0.6 com 8 corridas
por braço. Esse efeito é decidido pelo prompt do ORQUESTRADOR; o 2.3.0 só
descreve quando marcar `asks_which_indicator`, e é isso que aqui se mede.

A diferença prática é o custo: uma chamada por corrida em vez do ciclo inteiro,
o que torna n grande possível — e era poder estatístico, não fenómeno, o que
faltava para decidir.

Dois conjuntos, e o segundo é a condição de NÃO-REGRESSÃO:

  "qual"  perguntas cuja resposta É um indicador, escolhido comparando-os
  vagas   perguntas com uma frase de indicador imprecisa, que querem um VALOR

Marcar as primeiras e não marcar as segundas é o comportamento desejado. O
prompt 2.2.0 já marca as primeiras (medido na ADR 143), por isso o que esta
corrida tem de responder é se o 2.3.0 acrescenta algo — ou se o campo se
explica sozinho pelo nome no esquema JSON.
"""

import argparse
import asyncio
import collections
import json
import logging
import pathlib

from sqlalchemy import select

from src.api.db import get_session_factory
from src.api.logging_config import configure_logging
from src.models.contracts import RewrittenQuestion
from src.models.db import PromptVersion
from src.tools import llm

SAIDA = pathlib.Path("evals/ab_contextualizer_2_3_0.json")

QUAL = [
    "Que indicador de pobreza tem dados mais recentes para a Etiópia?",
    "Qual dos indicadores de desflorestação tem a série mais longa?",
    "Which emissions indicator is available for Angola?",
    "Qual indicador de energia devo usar para comparar Polónia e Vietname?",
    "Which water indicator has the best coverage for Cabo Verde?",
]
VAGAS = [
    "Qual foi a poluição do Brasil em 2022?",
    "Como está a energia em Angola?",
    "What is pollution like in Vietnam?",
    "Dá-me dados de água para a Etiópia.",
    "Qual é a situação do emprego na África do Sul?",
]

logger = logging.getLogger(__name__)


async def _templates() -> dict[str, str]:
    async with get_session_factory()() as sessao:
        linhas = (
            await sessao.execute(
                select(PromptVersion.version, PromptVersion.template)
                .where(PromptVersion.name == "contextualizer_rewrite")
                .where(PromptVersion.version.in_(["2.2.0", "2.3.0"]))
            )
        ).all()
    return {v: t for v, t in linhas}


async def _marca(template: str, versao: str, pergunta: str) -> bool | None:
    """Se o modelo marcou `asks_which_indicator` em alguma intenção.

    None quando a chamada falhou: contado à parte, porque uma falha não é um
    "não marcou" — misturá-las inflacionaria o braço que falhar mais."""
    prompt = template.format(history="(sem histórico)", new_message=pergunta)
    try:
        completion = await llm.complete(
            prompt,
            response_model=RewrittenQuestion,
            prompt_version=f"contextualizer_rewrite:{versao}",
        )
    except Exception:  # noqa: BLE001 - uma falha é um resultado em falta, não um zero
        logger.exception("ab_call_failed", extra={"version": versao})
        return None
    return any(getattr(i, "asks_which_indicator", False) for i in completion.parsed.intents)


async def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser()
    parser.add_argument("--reps", type=int, default=4, help="repetições por pergunta e versão")
    parser.add_argument("--pausa", type=float, default=1.5, help="segundos entre chamadas (TPM)")
    args = parser.parse_args()

    templates = await _templates()
    contagens: dict[tuple[str, str], collections.Counter] = collections.defaultdict(
        collections.Counter
    )
    detalhe = []

    for versao, template in sorted(templates.items()):
        for conjunto, perguntas in (("qual", QUAL), ("vagas", VAGAS)):
            for pergunta in perguntas:
                for _ in range(args.reps):
                    marcou = await _marca(template, versao, pergunta)
                    chave = (versao, conjunto)
                    contagens[chave]["falhou" if marcou is None else str(marcou)] += 1
                    detalhe.append(
                        {
                            "version": versao,
                            "set": conjunto,
                            "question": pergunta,
                            "marked": marcou,
                        }
                    )
                    await asyncio.sleep(args.pausa)
            marcadas = contagens[(versao, conjunto)]["True"]
            total = sum(contagens[(versao, conjunto)].values())
            print(f"{versao} {conjunto}: marcadas {marcadas}/{total}", flush=True)

    print("\n=== RESULTADO")
    for (versao, conjunto), c in sorted(contagens.items()):
        total = sum(c.values())
        print(
            f"  {versao} {conjunto:6} marcadas={c['True']}/{total} "
            f"não={c['False']} falhas={c['falhou']}"
        )
    SAIDA.write_text(json.dumps(detalhe, indent=1, ensure_ascii=False) + "\n")
    print(f"\nescrito em {SAIDA}")


if __name__ == "__main__":
    asyncio.run(main())

"""A ponte semântica aguenta-se fora do inglês? Três indicadores, 47 línguas.

PORQUE EXISTE. A arquitetura afirma 47 línguas suportadas, e isso é verdade
sobre as MENSAGENS do sistema — estão traduzidas e há teste que o garante. Não
diz nada sobre a qualidade das respostas nessas línguas, e a evidência que havia
eram 80 casos em cinco línguas latinas mais n=1 em japonês e árabe (ADR 227,
docs/hipoteses/multilingue.md).

PORQUE NÃO CORRE O GRAFO. O que varia entre línguas é a RESOLUÇÃO do indicador —
medida com um embedding e uma busca no Qdrant. Correr o turno inteiro custaria
mais de uma hora para medir a mesma coisa com mais ruído pelo meio.

MÉTODO. Três indicadores com nomes muito diferentes entre si, a frase-fonte em
inglês traduzida para cada língua suportada por uma passagem de LLM, e o top-1 do
patamar semântico comparado com o código esperado. Três chegam para a afirmação
que se quer sustentar — a ponte aguenta-se ou não —, e não pretendem medir
cobertura do catálogo.

RESSALVA A DECLARAR COM O NÚMERO. As frases são traduzidas por um LLM, não por
falantes nativos, tal como as mensagens do catálogo. Não é circular — quem
traduz (gpt-5-mini) e quem resolve (text-embedding-3-small) são modelos
diferentes — mas uma tradução má conta como falha de resolução, e isso
sobrestima o erro em vez de o esconder.

    uv run --env-file .env python -m scripts.thesis.eval_semantic_bridge            # mede
    uv run --env-file .env python -m scripts.thesis.eval_semantic_bridge --traduzir # retraduz
"""

import asyncio
import json
import logging
import pathlib
import sys

from pydantic import BaseModel

from src.api.logging_config import configure_logging
from src.i18n.catalog import SUPPORTED_LOCALES
from src.tools import embeddings, llm, qdrant

ALVOS: dict[str, str] = {
    "AG.LND.FRST.ZS": "forest area",
    "EG.ELC.ACCS.ZS": "access to electricity",
    "EN.GHG.ALL.PC.CE.AR5": "greenhouse gas emissions per capita",
}

FRASES = pathlib.Path("scripts/thesis/semantic_bridge_phrases.json")
RESULTADOS = pathlib.Path("scripts/thesis/semantic_bridge_results.json")
PAUSA_SEGUNDOS = 8.0


class _Traducao(BaseModel):
    phrases: list[str]


async def traduzir() -> None:
    """Uma chamada por língua, as três frases de uma vez."""
    logger = logging.getLogger(__name__)
    fonte = list(ALVOS.values())
    saida: dict[str, list[str]] = {"en": fonte}
    alvos = sorted(set(SUPPORTED_LOCALES) - {"en"})
    for i, lingua in enumerate(alvos, start=1):
        prompt = (
            f"Translate each phrase into {lingua} (ISO 639-1). These are how a person "
            "would NAME the topic when asking a question — short noun phrases, not "
            "sentences. Keep the same specificity and add no terms the original does "
            f"not have. Return exactly {len(fonte)} phrases, in order.\n\n"
            + "\n".join(f"- {p}" for p in fonte)
        )
        try:
            completion = await llm.complete(
                prompt, response_model=_Traducao, prompt_version="adhoc:bridge"
            )
            frases = completion.parsed.phrases
        except Exception:  # noqa: BLE001 - uma língua falhada não derruba a corrida
            logger.exception("bridge_translate_failed", extra={"locale": lingua})
            continue
        if len(frases) != len(fonte):
            logger.error("bridge_translate_count", extra={"locale": lingua, "n": len(frases)})
            continue
        saida[lingua] = [f.strip() for f in frases]
        logger.info("bridge_translated", extra={"locale": lingua, "done": i, "total": len(alvos)})
        # O deployment tem 50k tokens/minuto e cada chamada leva o prompt inteiro.
        await asyncio.sleep(PAUSA_SEGUNDOS)
    FRASES.write_text(json.dumps(saida, ensure_ascii=False, indent=2) + "\n")


async def medir() -> None:
    logger = logging.getLogger(__name__)
    frases: dict[str, list[str]] = json.loads(FRASES.read_text())
    codigos = list(ALVOS)
    linhas = []
    for lingua, textos in sorted(frases.items()):
        for esperado, texto in zip(codigos, textos, strict=True):
            vetor = (await embeddings.embed([texto]))[0]
            resultados = await qdrant.search_indicators(vetor, top_k=1)
            codigo, nome, pontuacao = resultados[0] if resultados else (None, None, 0.0)
            linhas.append(
                {
                    "locale": lingua,
                    "phrase": texto,
                    "expected": esperado,
                    "top1": codigo,
                    "top1_name": nome,
                    "score": round(float(pontuacao), 4),
                    "correct": codigo == esperado,
                }
            )
    RESULTADOS.write_text(json.dumps(linhas, ensure_ascii=False, indent=2) + "\n")
    certos = sum(1 for linha in linhas if linha["correct"])
    logger.info("bridge_done", extra={"rows": len(linhas), "correct": certos})
    print(f"{certos}/{len(linhas)} resolvem para o indicador certo")


async def main() -> None:
    configure_logging()
    if "--traduzir" in sys.argv or not FRASES.exists():
        await traduzir()
    await medir()


if __name__ == "__main__":
    asyncio.run(main())

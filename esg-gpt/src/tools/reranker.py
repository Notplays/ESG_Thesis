"""Cross-encoder reranker — estágio 2 da recuperação (condição C1 da H3).

LOCAL, ao contrário dos embeddings, que são de API: é um modelo pequeno, corre
em CPU e cobrar-lhe tokens por excerto seria pagar por cada candidato
recuperado, não por cada resposta.

Porque é que um cross-encoder ordena melhor do que o bi-encoder do estágio 1:
o bi-encoder embebe a pergunta e o excerto SEPARADAMENTE e compara vetores, o
que obriga cada excerto a ter uma representação única que sirva para qualquer
pergunta. O cross-encoder lê os dois JUNTOS e pontua o par, e por isso pode
ver que "fechou as centrais a carvão" responde a "porque caíram as emissões"
— uma relação que nenhum dos dois vetores isolados carrega. É também por isso
que não substitui o estágio 1: pontuar a pergunta contra o corpus inteiro
custaria uma passagem do modelo por excerto.

Multilingue de propósito. O corpus e as perguntas atravessam 47 línguas, e um
reranker treinado só em inglês (`ms-marco-MiniLM`, o mais comum) reordenaria
pior precisamente nos casos em que a pergunta e o documento não estão na mesma
língua — que é o caso normal aqui.

Medido nesta VPS, em CPU: ~150-240ms para 10 pares, e ~10s para carregar o
modelo à primeira vez. Abaixo da linha dos 500ms que a proposta pré-definiu
como gatilho para quantização ou para reduzir o top-K (§7.1).
"""

import asyncio
import logging
import math
import os
from typing import Any

logger = logging.getLogger(__name__)

# mMARCO multilingue, 12 camadas, 384 dims de estado escondido — o mais pequeno
# dos multilingues com qualidade publicada em mMARCO.
DEFAULT_MODEL = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
# 512 tokens é exactamente o teto de uma folha (MAX_LEAF_TOKENS na ingestão), o
# que garante que nenhum excerto é truncado a meio ao ser pontuado.
MAX_LENGTH = 512

_model: Any = None


def is_enabled() -> bool:
    return os.environ.get("RERANK_ENABLED", "true").strip().lower() in {"1", "true", "yes"}


def _load():
    """Carregado uma vez por processo, à primeira utilização.

    Não no arranque: um processo que nunca receba uma pergunta interpretativa
    não deve pagar 10s de carregamento nem a memória do modelo, e o healthcheck
    do compose não deve depender de um download do HuggingFace."""
    global _model
    if _model is None:
        from sentence_transformers import CrossEncoder

        nome = os.environ.get("RERANK_MODEL", DEFAULT_MODEL)
        logger.info("reranker_loading", extra={"model": nome})
        _model = CrossEncoder(nome, max_length=MAX_LENGTH, device="cpu")
    return _model


def _probability(logit: float) -> float:
    """Logit -> [0, 1] por sigmoide.

    Monótona, por isso a ORDEM não muda — o que muda é a escala ser comparável
    entre perguntas. Sem isto um limiar absoluto não significa nada: o logit
    bruto de um par relevante varia com o comprimento do excerto e com a
    língua, e a §6.8 quer um corte ("< 0.4") que valha para qualquer pergunta.
    """
    if logit >= 0:
        return 1.0 / (1.0 + math.exp(-logit))
    # Forma equivalente para logits muito negativos: exp(-logit) transborda.
    exponencial = math.exp(logit)
    return exponencial / (1.0 + exponencial)


async def score(query: str, textos: list[str]) -> list[float]:
    """Relevância de cada texto para a pergunta, em [0, 1] e na mesma ordem.

    Corre num thread: é trabalho de CPU e bloquearia o event loop do FastAPI
    durante centenas de milissegundos, o que a um pedido concorrente custaria
    a latência inteira desta pontuação."""
    if not textos:
        return []
    modelo = await asyncio.to_thread(_load)
    pares = [(query, texto) for texto in textos]
    logits = await asyncio.to_thread(modelo.predict, pares)
    return [_probability(float(valor)) for valor in logits]

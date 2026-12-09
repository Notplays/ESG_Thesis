"""Embeddings client. Precisa começar na Fase 2.5 (IMPLEMENTATION_PLAN.md
item 5, camada semântica da cascata híbrida), não só na Fase 4 — a coleção
Qdrant `indicator_metadata` já usa este cliente. Proposta §5.17.

`text-embedding-3-small` (1536 dims) via Azure AI Foundry, desde a Fase 1
em todas as fases, SEMPRE — ao contrário de src/tools/llm.py, não há
troca de provider por env var aqui (proposta §5.17: "o mesmo modelo do
início ao fim elimina a re-indexação na transição dev→avaliação").
SIMÉTRICO — sem prefixos query/passage, sem task_type (regra E5 não se
aplica); o prompt/input passa tal e qual.

Mesmo padrão de cliente OpenAI-compatível + pool singleton de
src/tools/llm.py (endpoint .../openai/v1 do Foundry fala com o SDK
`openai` puro, confirmado nessa camada). Timeout/retry espelham llm.py
(10s×2) — a proposta não dá um número próprio para embeddings, mas é o
mesmo provider e o mesmo tipo de chamada de rede.
"""

import asyncio
import logging
import os

import openai

logger = logging.getLogger(__name__)

EMBEDDING_DIM = 1536
# Um lote de 64 excertos não é uma chamada pequena; 10s era o tecto de uma
# chamada de item único (ADR 130).
REQUEST_TIMEOUT_SECONDS = 60.0
# Uma frase da pergunta, não um lote (ADR 424): responde em 0,1–1 s, e medido ao
# vivo um pedido pendurado custou 27 s a um lookup em silêncio. 10 s fica para
# lotes pequenos; os 60 s só para os lotes da ingestão.
QUERY_TIMEOUT_SECONDS = 10.0
_LOTE_PEQUENO = 8
# A quota é POR MINUTO (medida: 425 000 tokens/min neste deployment, ~17
# lotes de 64). Duas tentativas com 1s de pausa esgotam-se dentro da mesma
# janela e matam uma ingestão inteira — foi o que aconteceu ao lote 17.
RETRY_ATTEMPTS = 5
MAX_BACKOFF_SECONDS = 65.0

_client: openai.AsyncOpenAI | None = None


def get_client() -> openai.AsyncOpenAI:
    global _client
    if _client is None:
        _client = openai.AsyncOpenAI(
            base_url=os.environ["AZURE_FOUNDRY_ENDPOINT"],
            api_key=os.environ["AZURE_FOUNDRY_API_KEY"],
            # See src/tools/llm.py: the SDK's own retries multiply ours
            # instead of replacing them (ADR 104).
            max_retries=0,
        )
    return _client


def _backoff_seconds(exc: Exception, attempt: int) -> float:
    cabecalhos = getattr(getattr(exc, "response", None), "headers", None) or {}
    bruto = cabecalhos.get("retry-after")
    if bruto:
        try:
            return min(float(bruto), MAX_BACKOFF_SECONDS)
        except (TypeError, ValueError):
            pass
    return float(2 ** (attempt - 1))


async def embed(texts: list[str]) -> list[list[float]]:
    client = get_client()
    model = os.environ["AZURE_FOUNDRY_EMBEDDING_DEPLOYMENT"]

    timeout = QUERY_TIMEOUT_SECONDS if len(texts) <= _LOTE_PEQUENO else REQUEST_TIMEOUT_SECONDS
    last_exc: Exception | None = None
    response = None
    for attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            response = await client.embeddings.create(model=model, input=texts, timeout=timeout)
            break
        except (
            openai.APITimeoutError,
            openai.RateLimitError,
            openai.APIConnectionError,
            openai.InternalServerError,
        ) as exc:
            last_exc = exc
            # Cada tentativa falhada fica no log: antes passavam em silêncio, e
            # 27 s de um lookup não tinham explicação nenhuma (ADR 424).
            logger.warning(
                "embeddings_retry",
                extra={"attempt": attempt, "error": type(exc).__name__, "texts": len(texts)},
            )
            # O servidor diz QUANTO esperar num 429; adivinhar é bater na
            # mesma parede com passos extra (ADR 130).
            if attempt < RETRY_ATTEMPTS:
                await asyncio.sleep(_backoff_seconds(exc, attempt))

    if response is None:
        # A mensagem nomeia a causa real: um 429 reportado como "unreachable"
        # manda quem lê os logs procurar um problema de rede que não existe.
        raise RuntimeError(
            f"Embeddings API failed after {RETRY_ATTEMPTS} attempts: {type(last_exc).__name__}"
        ) from last_exc

    return [item.embedding for item in response.data]

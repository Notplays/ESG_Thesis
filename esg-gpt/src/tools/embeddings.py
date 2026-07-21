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

import os

import openai

EMBEDDING_DIM = 1536
REQUEST_TIMEOUT_SECONDS = 10.0
RETRY_ATTEMPTS = 2

_client: openai.AsyncOpenAI | None = None


def get_client() -> openai.AsyncOpenAI:
    global _client
    if _client is None:
        _client = openai.AsyncOpenAI(
            base_url=os.environ["AZURE_FOUNDRY_ENDPOINT"],
            api_key=os.environ["AZURE_FOUNDRY_API_KEY"],
        )
    return _client


async def embed(texts: list[str]) -> list[list[float]]:
    client = get_client()
    model = os.environ["AZURE_FOUNDRY_EMBEDDING_DEPLOYMENT"]

    last_exc: Exception | None = None
    response = None
    for _attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            response = await client.embeddings.create(
                model=model, input=texts, timeout=REQUEST_TIMEOUT_SECONDS
            )
            break
        except (
            openai.APITimeoutError,
            openai.RateLimitError,
            openai.APIConnectionError,
            openai.InternalServerError,
        ) as exc:
            last_exc = exc

    if response is None:
        raise TimeoutError(
            f"Embeddings API unreachable after {RETRY_ATTEMPTS} attempts"
        ) from last_exc

    return [item.embedding for item in response.data]

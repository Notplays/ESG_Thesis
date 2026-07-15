"""LLM client abstraction. Fase 2.2 (IMPLEMENTATION_PLAN.md), proposta §5.12.

Cliente OpenAI único — Groq (dev) e Azure Foundry (avaliação) são ambos
API-compatíveis OpenAI atrás desta camada. Troca de provider = env vars
(LLM_PROVIDER/LLM_MODEL/LLM_BASE_URL), nunca código. Regista a string
EXATA de versão do modelo em cada chamada (proposta §5.8 — lineage).
"""


async def complete(prompt: str, *, response_model: type, prompt_version: str) -> tuple:
    """Retorna (parsed_response, model_version_string, token_usage)."""
    raise NotImplementedError("Fase 2: abstração LLM (Groq/Foundry por env)")

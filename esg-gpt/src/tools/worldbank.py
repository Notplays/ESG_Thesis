"""World Bank API client. Fase 1.6 (IMPLEMENTATION_PLAN.md).

LER a skill worldbank-api ANTES de implementar. Precisa de: retry,
null-checks, cache Redis, snapshots Postgres imutáveis
(data_snapshot_id — proposta §5.8), e ingestão do catálogo para
indicator_catalog.
"""


async def fetch_indicator(
    indicator_code: str, country_code: str, timeout: float = 3.0
) -> dict:
    raise NotImplementedError("Fase 1: cliente World Bank")


async def get_cached_or_fetch(indicator_code: str, country_code: str) -> dict:
    """Cache Redis + fallback à API; usado pelo agente de Recuperação Estruturada (§6.3)."""
    raise NotImplementedError("Fase 1: cache + snapshot")

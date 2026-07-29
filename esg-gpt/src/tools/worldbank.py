"""World Bank API client. Fase 1.6 (IMPLEMENTATION_PLAN.md).

LER .claude/skills/worldbank-api/SKILL.md ANTES de mexer aqui — verificado
ao vivo contra api.worldbank.org, cobre a forma exata da resposta, o
formato de erro (1 elemento, sem array de dados), null = dado em falta, e
a duplicidade ISO2/ISO3 do código de país.

Cache em duas camadas com TTLs DIFERENTES de propósito (proposta §5.14):
Redis é o hot cache — curto (24h), existe para respostas rápidas e para
não deixar memória presa a chaves paradas; não é, por si só, a garantia de
frescura. Postgres api_cache é a camada durável — mais longa (7d), porque
a maioria dos indicadores WDI só é atualizada mensal/trimestral/
anualmente; uma semana de tolerância raramente serve dado desatualizado
na prática, e evita bater na API real com essa frequência. O serviço
redis do compose não tem volume — um restart apaga tudo — é o Postgres
que aguenta esse cenário sem cair para a API. Cada fetch que chega mesmo
à API grava uma linha NOVA e imutável em data_snapshots (§5.8) — nunca
UPDATE; re-executar contra o mesmo data_snapshot_id tem de reproduzir o
mesmo output.
"""

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import TypedDict

import httpx
from sqlalchemy import select

from src.api.db import get_redis, get_session_factory
from src.models.db import ApiCache, DataSnapshot, IndicatorCatalog

logger = logging.getLogger(__name__)

BASE_URL = "https://api.worldbank.org/v2"
REDIS_CACHE_TTL_SECONDS = 24 * 3600  # hot layer — turnover diário, não é a garantia de frescura
POSTGRES_CACHE_TTL_SECONDS = 7 * 24 * 3600  # camada durável — cadência real dos indicadores WDI
RETRY_ATTEMPTS = 3
REQUEST_TIMEOUT_SECONDS = 3.0


class RawWorldBankData(TypedDict):
    indicator_code: str
    country_code: str
    values: dict[str, float | None]  # {"2020": 123.4, "2021": None} — null = falta
    coverage_ratio: float
    first_year: int | None
    last_year: int | None


class CachedWorldBankData(RawWorldBankData):
    cache_hit: bool
    data_snapshot_id: str


class WorldBankAPIError(Exception):
    """Erro reportado pela própria API (indicador/país inválido ou
    arquivado) — forma de resposta distinta (skill worldbank-api), NUNCA
    tratado como transitório: não faz sentido re-tentar um indicador que
    não existe."""


async def _request_entries(
    url: str,
    params: dict[str, str],
    *,
    log_context: dict[str, str],
    timeout: float,
) -> list[dict]:
    """Chamada real à API, com retry (transitório: timeout/5xx) — proposta
    §5.14 (WB API 3s×3). Nunca faz retry de um WorldBankAPIError. Partilhado
    por fetch_indicator (1 país) e fetch_indicator_bulk (ADR 24, vários
    países numa só chamada) — mesma forma de resposta/erro nos dois."""
    last_exc: Exception | None = None
    payload = None
    for attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.get(url, params=params)
                resp.raise_for_status()
            payload = resp.json()
            break
        except (httpx.TimeoutException, httpx.HTTPStatusError) as exc:
            last_exc = exc
            logger.warning("worldbank_api_retry", extra={**log_context, "attempt": attempt})

    if payload is None:
        logger.error("worldbank_api_timeout", extra=log_context)
        raise TimeoutError(
            f"World Bank API unreachable after {RETRY_ATTEMPTS} attempts"
        ) from last_exc

    # skill worldbank-api: erro vem num array de 1 elemento, sem dados —
    # tem de ser verificado ANTES de indexar payload[1].
    if len(payload) == 1:
        reason = payload[0].get("message", [{}])[0].get("value", "unknown error")
        logger.warning("worldbank_unresolvable_indicator", extra={**log_context, "reason": reason})
        raise WorldBankAPIError(reason)

    _metadata, entries = payload
    # skill worldbank-api: zero resultados no range -> entries é None, não []
    return entries or []


async def fetch_indicator(
    indicator_code: str,
    country_code: str,
    *,
    date_range: str | None = None,
    timeout: float = REQUEST_TIMEOUT_SECONDS,
) -> RawWorldBankData:
    params: dict[str, str] = {"format": "json", "per_page": "1000"}
    if date_range:
        params["date"] = date_range

    url = f"{BASE_URL}/country/{country_code}/indicator/{indicator_code}"
    entries = await _request_entries(
        url,
        params,
        log_context={"indicator_code": indicator_code, "country_code": country_code},
        timeout=timeout,
    )

    values: dict[str, float | None] = {entry["date"]: entry["value"] for entry in entries}
    total = len(values)
    non_null = sum(1 for v in values.values() if v is not None)
    coverage_ratio = (non_null / total) if total else 0.0

    # first_year/last_year mean "first/last year WITH a value" — years is
    # filtered to non-null entries, not every year the API returned. The
    # WB API returns an entry for every year in range regardless of data
    # (value=None), so an unfiltered `values` would make these fields mean
    # "range queried", not "range with real data" — silently wrong for
    # anything reading them as "since when does this indicator have data"
    # (confirmed live, ADR 41: a question like this defaults to derived_
    # analysis today, which correctly skips None values itself, but a
    # lookup-classified version reading these fields directly would not).
    years = sorted(int(y) for y, v in values.items() if v is not None)

    return {
        "indicator_code": indicator_code,
        "country_code": country_code,
        "values": values,
        "coverage_ratio": coverage_ratio,
        "first_year": years[0] if years else None,
        "last_year": years[-1] if years else None,
    }


def _cache_key(indicator_code: str, country_code: str, date_range: str | None) -> str:
    return f"worldbank:{country_code}:{indicator_code}:{date_range or 'all'}"


async def get_cached_or_fetch(
    indicator_code: str,
    country_code: str,
    *,
    date_range: str | None = None,
) -> CachedWorldBankData:
    """Redis (hot, TTL nativo, 24h) -> Postgres api_cache (expires_at checado
    à mão — Postgres não tem TTL nativo; a linha fica na tabela até ser
    reescrita — 7d) -> API real. O serviço redis do compose não tem volume,
    um restart apaga tudo — é para isso que o Postgres serve de rede de
    segurança. Usado pelo agente de Recuperação Estruturada (§6.3)."""
    cache_key = _cache_key(indicator_code, country_code, date_range)

    cached_raw = await get_redis().get(cache_key)
    if cached_raw is not None:
        cached: CachedWorldBankData = json.loads(cached_raw)
        cached["cache_hit"] = True
        return cached

    session_factory = get_session_factory()
    async with session_factory() as session:
        now = datetime.now(UTC)
        # Sem filtro de expires_at aqui de propósito: precisamos de saber se
        # a linha existe mesmo expirada, para decidir UPDATE vs INSERT
        # (cache_key é PK — um INSERT cego sobre uma linha expirada rebenta
        # com IntegrityError).
        existing = await session.scalar(select(ApiCache).where(ApiCache.cache_key == cache_key))

        if existing is not None and existing.expires_at > now:
            # SÓ LEITURA: nunca atribuir a existing.expires_at aqui nem
            # chamar session.commit() — servir um cache-hit não pode
            # prolongar a validade da linha no Postgres (isso pertence só
            # ao ramo de fetch novo, abaixo). O TTL do Redis fica limitado
            # ao que resta no Postgres (nunca os 24h inteiros), para o
            # Redis nunca prometer mais frescura do que a própria fonte
            # (Postgres) ainda garante.
            result: CachedWorldBankData = {**existing.response, "cache_hit": True}
            ttl_remaining = max(int((existing.expires_at - now).total_seconds()), 1)
            await get_redis().set(
                cache_key, json.dumps(result), ex=min(REDIS_CACHE_TTL_SECONDS, ttl_remaining)
            )
            return result

        data = await fetch_indicator(indicator_code, country_code, date_range=date_range)

        snapshot_id = uuid.uuid4()
        result = {
            **data,
            "cache_hit": False,
            "data_snapshot_id": str(snapshot_id),
        }
        session.add(
            DataSnapshot(
                id=snapshot_id,
                indicator_code=data["indicator_code"],
                country_code=data["country_code"],
                values=data["values"],
                coverage_ratio=data["coverage_ratio"],
                first_year=data["first_year"],
                last_year=data["last_year"],
            )
        )
        expires_at = now + timedelta(seconds=POSTGRES_CACHE_TTL_SECONDS)
        if existing is not None:
            existing.response = dict(result)
            existing.expires_at = expires_at
        else:
            session.add(
                ApiCache(
                    cache_key=cache_key,
                    indicator_code=indicator_code,
                    country_code=country_code,
                    response=dict(result),
                    expires_at=expires_at,
                )
            )
        await session.commit()

    await get_redis().set(cache_key, json.dumps(result), ex=REDIS_CACHE_TTL_SECONDS)
    return result


# ADR 24 (docs/decisions.md) — âmbito populacional (ADR 18/20): 1
# indicador, vários países numa SÓ chamada (country=all ou lista
# ';'-separada — skill worldbank-api confirma que a API aceita as duas
# formas). Janela de anos limitada (BULK_YEAR_WINDOW) em vez do histórico
# completo — 217 países × todo o histórico seria uma resposta enorme só
# para escolher 1 ano; os últimos anos já chegam para achar um "último ano
# comum" razoável.
BULK_YEAR_WINDOW = 10


def _bulk_country_selector(country_codes: list[str] | None) -> str:
    return "all" if country_codes is None else ";".join(sorted(country_codes))


# payload maior (até ~217 países x 10 anos), REQUEST_TIMEOUT_SECONDS (3s)
# é curto demais aqui — confirmado ao vivo (docs/decisions.md, ADR 24).
BULK_REQUEST_TIMEOUT_SECONDS = 15.0


async def fetch_indicator_bulk(
    indicator_code: str,
    country_codes: list[str] | None,
    *,
    requested_year: int | None = None,
    timeout: float = BULK_REQUEST_TIMEOUT_SECONDS,
) -> dict[int, dict[str, float | None]]:
    """country_codes=None -> 'all' (todos os países reais do World Bank).
    Devolve {ano: {country_code: valor}} — para os últimos BULK_YEAR_WINDOW
    anos por omissão (a escolha do "ano comum", ADR 18 decisão 2, fica
    para _pick_common_year, não aqui), ou só o ANO PEDIDO quando
    `requested_year` é dado (ADR 45) — sem isto, um ano fora da janela de
    10 anos (histórico antigo OU futuro, ex. 2030) nunca sequer chegava a
    ser pedido à API, por isso nunca podia ser distinguido de "não existe"
    vs. "não foi pedido"."""
    if requested_year is not None:
        date_range = f"{requested_year}:{requested_year}"
    else:
        current_year = datetime.now(UTC).year
        date_range = f"{current_year - BULK_YEAR_WINDOW}:{current_year}"
    country_selector = _bulk_country_selector(country_codes)

    params = {"format": "json", "per_page": "20000", "date": date_range}
    url = f"{BASE_URL}/country/{country_selector}/indicator/{indicator_code}"
    entries = await _request_entries(
        url,
        params,
        log_context={"indicator_code": indicator_code, "country_selector": country_selector},
        timeout=timeout,
    )

    by_year: dict[int, dict[str, float | None]] = {}
    for entry in entries:
        code = entry.get("countryiso3code")
        if not code:
            continue
        by_year.setdefault(int(entry["date"]), {})[code] = entry["value"]
    return by_year


def _pick_common_year(
    by_year: dict[int, dict[str, float | None]],
    requested_codes: list[str],
    *,
    requested_year: int | None = None,
) -> tuple[int | None, dict[str, float | None], float]:
    """Último ano com a MELHOR cobertura entre requested_codes (ADR 18
    decisão 2) — nunca o mais recente por país (misturaria anos
    diferentes entre países silenciosamente). Para no primeiro ano
    (mais recente) com cobertura total; senão fica com o melhor visto.

    ADR 45: quando `requested_year` é dado, NUNCA escolhe outro ano —
    devolve esse ano especificamente, com a cobertura real que tiver
    (0.0 se `by_year` não o contiver de todo, ex. um ano futuro sem
    dados reais). Antes desta distinção, um ano pedido sem dados era
    indistinguível de "nenhum ano foi pedido", e a função escolhia
    silenciosamente outro ano real como se respondesse ao pedido."""
    if requested_year is not None:
        year_values = by_year.get(requested_year, {})
        non_null = sum(1 for code in requested_codes if year_values.get(code) is not None)
        ratio = non_null / len(requested_codes) if requested_codes else 0.0
        return requested_year, year_values, ratio

    best_year, best_values, best_ratio = None, {}, -1.0
    for year in sorted(by_year, reverse=True):
        year_values = by_year[year]
        non_null = sum(1 for code in requested_codes if year_values.get(code) is not None)
        ratio = non_null / len(requested_codes) if requested_codes else 0.0
        if ratio > best_ratio:
            best_year, best_values, best_ratio = year, year_values, ratio
        if ratio == 1.0:
            break
    return best_year, best_values, best_ratio


async def get_cached_or_fetch_bulk(
    indicator_code: str,
    country_codes: list[str] | None,
    *,
    requested_year: int | None = None,
) -> tuple[dict[str, float | None], int | None, float, bool]:
    """Só Redis (TTL igual à camada hot per-país) — ADR 24: âmbito
    populacional ainda não tem lineage/Report (Fase 5) a justificar a
    camada durável Postgres + data_snapshots que o modo por-país tem
    (get_cached_or_fetch); extensão a fazer quando isso importar, não
    âmbito desta ronda. Devolve (valores por país, ano escolhido,
    coverage_ratio, cache_hit).

    `requested_year` (ADR 45) força o ano devolvido a ser exatamente
    esse — nunca a escolha automática de _pick_common_year — e entra na
    chave de cache (um pedido de 2030 nunca deve servir/poluir a
    entrada de cache do "ano mais recente" default, e vice-versa)."""
    country_selector = _bulk_country_selector(country_codes)
    cache_key = f"worldbank:bulk:{country_selector}:{indicator_code}:{requested_year or 'latest'}"

    cached_raw = await get_redis().get(cache_key)
    if cached_raw is not None:
        cached = json.loads(cached_raw)
        return cached["values"], cached["year"], cached["coverage_ratio"], True

    by_year = await fetch_indicator_bulk(
        indicator_code, country_codes, requested_year=requested_year
    )
    if country_codes is not None:
        requested_codes = country_codes
    else:
        requested_codes = sorted({code for values in by_year.values() for code in values})
    year, values, coverage_ratio = _pick_common_year(
        by_year, requested_codes, requested_year=requested_year
    )

    result = {"values": values, "year": year, "coverage_ratio": coverage_ratio}
    await get_redis().set(cache_key, json.dumps(result), ex=REDIS_CACHE_TTL_SECONDS)
    return values, year, coverage_ratio, False


async def list_catalog_codes() -> list[str]:
    """Todos os códigos do indicator_catalog — usado pela sondagem por
    país (ADR 28, indicator_scope="all", ADR 18 ponto 2b). Sem atalho
    tipo country=all para esta direção (a API do World Bank é por-
    indicador); percorrer o catálogo inteiro (~82 chamadas, cacheadas
    depois) é o preço aceite nesta ronda — filtro por tópico ficou
    documentado como melhoria futura, não implementado agora."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        rows = (await session.scalars(select(IndicatorCatalog.indicator_code))).all()
    return list(rows)


# ADR 27/30 (docs/decisions.md) — nomes dos campos que interessam no
# metatype (payload da rich metadata) -> nome da coluna em IndicatorCatalog.
# "Othernotes" não estava nos 14 campos originalmente listados no ADR 27
# — achado do utilizador ao inspecionar a página de metadados do
# DataBank: é onde a metodologia dos indicadores WGI vive de facto (não
# têm Statisticalconceptandmethodology), e um campo À PARTE, não um
# sinónimo — alguns indicadores (ex. SI.POV.GINI) têm os dois
# preenchidos com conteúdo diferente ao mesmo tempo, nunca fundidos aqui.
_RICH_METADATA_FIELDS = {
    "Longdefinition": "long_definition",
    "Periodicity": "periodicity",
    "Aggregationmethod": "aggregation_method",
    "Developmentrelevance": "development_relevance",
    "Limitationsandexceptions": "limitations_and_exceptions",
    "Statisticalconceptandmethodology": "statistical_methodology",
    "Othernotes": "other_notes",
}


async def fetch_indicator_metadata(indicator_code: str, source_id: str) -> dict[str, str]:
    """Endpoint mais rico descoberto no ADR 27 — 14 campos por indicador
    (metodologia, definição longa, periodicidade, ...), contra o endpoint
    principal (/v2/indicator/{code}) que só tem 4 úteis. source_id NUNCA
    é fixo — varia por indicador (confirmado ao vivo: 3 para os
    indicadores WGI, 57 para outros, nem sempre 75 como se assumiu
    inicialmente no ADR 27) — tem de vir da resposta do PRÓPRIO
    /v2/indicator/{code} desse indicador (campo source.id), lido pelo
    chamador (ingest_indicator_catalog).

    Achado ao vivo, diferente do endpoint principal: uma combinação
    (source_id, indicator_code) inválida devolve XML com status 200, não
    o formato de erro JSON de 1 elemento que a skill worldbank-api
    documenta para o resto da API — .json() rebenta com JSONDecodeError
    nesse caso, tratado aqui como "sem metadados", nunca propagado.
    Devolve {} (não None) quando não há nada — chamador nunca precisa de
    verificar None antes de .get()."""
    url = f"{BASE_URL}/en/sources/{source_id}/series/{indicator_code}/metadata"
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
        resp = await client.get(url, params={"format": "json"})
        resp.raise_for_status()

    try:
        payload = resp.json()
    except json.JSONDecodeError:
        logger.warning(
            "worldbank_rich_metadata_not_found",
            extra={"indicator_code": indicator_code, "source_id": source_id},
        )
        return {}

    try:
        metatype = payload["source"][0]["concept"][0]["variable"][0]["metatype"]
    except (KeyError, IndexError):
        logger.warning(
            "worldbank_rich_metadata_shape_unexpected",
            extra={"indicator_code": indicator_code, "source_id": source_id},
        )
        return {}

    return {item["id"]: item["value"] for item in metatype if item.get("value")}


async def ingest_indicator_catalog(indicator_codes: list[str]) -> None:
    """Puxa metadados de /v2/indicator/{code} (nome, unidade, source_note,
    topics) + a rich metadata do ADR 27 (fetch_indicator_metadata) e faz
    upsert em indicator_catalog. A lista de códigos em si (os ~60 do
    Sovereign ESG Data Portal) é curadoria de domínio — Fase 2, scan
    Tipo A (IMPLEMENTATION_PLAN.md) — não inventada aqui."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        for code in indicator_codes:
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
                resp = await client.get(f"{BASE_URL}/indicator/{code}", params={"format": "json"})
                resp.raise_for_status()
            payload = resp.json()

            if len(payload) == 1:
                logger.warning(
                    "worldbank_catalog_indicator_not_found", extra={"indicator_code": code}
                )
                continue

            _metadata, entries = payload
            if not entries:
                continue
            meta = entries[0]

            source_id = (meta.get("source") or {}).get("id")
            rich = await fetch_indicator_metadata(code, source_id) if source_id else {}
            rich_fields = {column: rich.get(key) for key, column in _RICH_METADATA_FIELDS.items()}

            existing = await session.scalar(
                select(IndicatorCatalog).where(IndicatorCatalog.indicator_code == code)
            )
            if existing:
                existing.name = meta["name"]
                existing.unit = meta.get("unit") or None
                existing.source_note = meta.get("sourceNote")
                existing.source_organization = meta.get("sourceOrganization")
                existing.topics = meta.get("topics")
                for column, value in rich_fields.items():
                    setattr(existing, column, value)
                existing.last_synced_at = datetime.now(UTC)
            else:
                session.add(
                    IndicatorCatalog(
                        indicator_code=code,
                        name=meta["name"],
                        unit=meta.get("unit") or None,
                        source_note=meta.get("sourceNote"),
                        source_organization=meta.get("sourceOrganization"),
                        topics=meta.get("topics"),
                        **rich_fields,
                    )
                )
            logger.info("worldbank_catalog_synced", extra={"indicator_code": code})
        await session.commit()

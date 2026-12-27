"""World Bank API client.

See .claude/skills/worldbank-api/SKILL.md for the verified response/error
shapes before changing this file.

Two-tier cache with deliberately different TTLs: Redis is the hot cache
(24h, fast reads, no stale memory buildup — not itself a freshness
guarantee) and has no volume in compose (a restart clears it). Postgres
`api_cache` is the durable layer (7d — most WDI indicators only update
monthly/quarterly/annually, so a week of staleness rarely matters in
practice, and it survives a Redis restart). Every fetch that actually
reaches the API writes a new, immutable row to `data_snapshots` — never an
update — so replaying the same data_snapshot_id always reproduces the same
output.
"""

import asyncio
import json
import logging
import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import TypedDict

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from src.api.db import get_redis, get_session_factory
from src.models.db import ApiCache, BulkApiCache, BulkDataSnapshot, DataSnapshot, IndicatorCatalog

logger = logging.getLogger(__name__)

BASE_URL = "https://api.worldbank.org/v2"


def cache_enabled() -> bool:
    """Se as camadas de cache são LIDAS. As escritas acontecem sempre.

    A proposta (§7) exige `CACHE_ENABLED=false` na avaliação, e o interruptor
    nunca existiu — as prioridades falavam dele como se existisse. Sem ele a
    avaliação mede o nosso cache: medido (ADR 182), uma entrada escrita antes de
    uma correção continuava a servir o ano errado às corridas, e o código
    corrigido não chegava ao resultado.

    Lido a cada chamada e não no import, para um teste o poder mudar e para a
    avaliação não precisar de reiniciar nada.

    As ESCRITAS continuam ligadas de propósito: uma corrida com leitura desligada
    deixa o cache mais correto do que o encontrou, em vez de o deixar envenenado
    para a corrida seguinte. É o que resolve o problema sem apagar nada.
    """
    return os.environ.get("CACHE_ENABLED", "true").strip().lower() not in (
        "false",
        "0",
        "no",
    )


REDIS_CACHE_TTL_SECONDS = 24 * 3600  # hot layer — turnover diário, não é a garantia de frescura
POSTGRES_CACHE_TTL_SECONDS = 7 * 24 * 3600  # camada durável — cadência real dos indicadores WDI
# Cinco tentativas curtas em vez de três longas (ADR 354).
#
# Medido a 2026-11-18, com a API degradada: um pedido ou responde em menos de
# 0,2 s — 0,04 s para uma série de 14 KB, que só pode vir da borda da
# Cloudflare — ou NUNCA responde. Não há nada pelo meio. Esperar 20 s por
# tentativa era esperar por uma resposta que, quando existe, chega em
# milissegundos; e três tentativas davam três oportunidades em 63 s.
#
# Com 8 s e cinco tentativas o tecto é parecido (~55 s com o backoff) e as
# oportunidades passam a cinco. O que isto compra é PROBABILIDADE de acertar
# numa borda quente, que é a forma desta avaria.
RETRY_ATTEMPTS = 5
# Medido a 2026-10-23, contra a API real e com a cache fria (ADR 244):
#
#     um país,   uma série          0.25 s
#     cinco países, uma série       0.28 s
#     TODOS os países, um ano       7.0  s   <- o nosso tecto era 3.0
#
# O tecto de três segundos não media a API a falhar: media-a a responder a um
# pedido grande. Uma corrida completa do conjunto deu dez `worldbank_api_retry`
# e três casos de lookup simples a saírem `delivered_incomplete` com "World Bank
# API unreachable after 3 attempts" — e a mesma API a responder em 0.05 s
# segundos depois.
#
# 20 s é ~3x o pior caso medido. Não é generosidade: o custo de esperar é
# latência num pedido que ia falhar de qualquer forma, e o custo de não esperar
# é dizer ao leitor que não há dados quando há.
# 8 s e não 20: ver o comentário do RETRY_ATTEMPTS. Quarenta vezes a latência
# de uma resposta saudável observada, e nenhuma resposta legítima medida passou
# de 0,5 s.
REQUEST_TIMEOUT_SECONDS = 8.0
# Uma série de POUCOS países (ADR 424): saudável responde em 0,25–0,28 s, e o
# ADR 354 mediu que, degradada, ou responde em menos de 0,2 s ou não responde.
# Medido ao vivo: duas tentativas penduradas de 8 s custaram 21 s a uma pergunta
# per capita. 2 s é ~7x a resposta saudável; o tecto de 8 s fica para o bulk e
# para as listas longas de países (uma região inteira).
SERIES_TIMEOUT_SECONDS = 2.0
_POUCOS_PAISES = 5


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
    """The API's own error response (invalid/archived indicator or
    country) — never treated as transient, there's no point retrying an
    indicator that doesn't exist."""


async def _request_entries(
    url: str,
    params: dict[str, str],
    *,
    log_context: dict[str, str],
    timeout: float,
) -> list[dict]:
    """Real API call with retry on transient errors (timeout/5xx) — never
    retries a WorldBankAPIError. Shared by fetch_indicator (one country)
    and fetch_indicator_bulk (many countries in one call).

    Exponential backoff between attempts (1s, 2s, ...) — retrying a rate
    limit or a momentarily overloaded API immediately, with no delay, tends
    to hit the same wall again; a growing pause gives it a chance to
    recover instead of hammering it."""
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
            if attempt < RETRY_ATTEMPTS:
                await asyncio.sleep(2 ** (attempt - 1))

    if payload is None:
        logger.error("worldbank_api_timeout", extra=log_context)
        raise TimeoutError(
            f"World Bank API unreachable after {RETRY_ATTEMPTS} attempts"
        ) from last_exc

    # An error comes back as a 1-element array with no data — must be
    # checked before indexing payload[1].
    if len(payload) == 1:
        reason = payload[0].get("message", [{}])[0].get("value", "unknown error")
        logger.warning("worldbank_unresolvable_indicator", extra={**log_context, "reason": reason})
        raise WorldBankAPIError(reason)

    _metadata, entries = payload
    # Zero results in range -> entries is None, not [].
    return entries or []


async def fetch_indicator(
    indicator_code: str,
    country_code: str,
    *,
    date_range: str | None = None,
    mrnev: int | None = None,
    timeout: float = SERIES_TIMEOUT_SECONDS,
) -> RawWorldBankData:
    """mrnev=N asks the API itself for the N most recent NON-NULL values
    (skipping years with no data) instead of the full history — much
    smaller/faster response for callers that only want "the latest known
    value" (e.g. fetch_indicator_survey). Mutually exclusive in practice
    with date_range: pass one or the other, not both."""
    params: dict[str, str] = {"format": "json", "per_page": "1000"}
    if date_range:
        params["date"] = date_range
    if mrnev:
        params["mrnev"] = str(mrnev)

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
    coverage_ratio = _coverage(non_null, total)

    # first_year/last_year mean "first/last year WITH a value", filtered to
    # non-null entries — the API returns an entry for every year in range
    # regardless of data (value=None), so leaving them unfiltered would
    # silently mean "range queried" instead of "range with real data".
    years = sorted(int(y) for y, v in values.items() if v is not None)

    return {
        "indicator_code": indicator_code,
        "country_code": country_code,
        "values": values,
        "coverage_ratio": coverage_ratio,
        "first_year": years[0] if years else None,
        "last_year": years[-1] if years else None,
    }


async def fetch_indicator_multi(
    indicator_code: str,
    country_codes: list[str],
    *,
    date_range: str | None = None,
    mrnev: int | None = None,
    timeout: float | None = None,
) -> dict[str, RawWorldBankData]:
    """Same as fetch_indicator, but for several countries in ONE API call
    (';'-joined country selector, same trick fetch_indicator_bulk already
    uses) instead of one call per country. Used by get_cached_or_fetch_many
    to collapse a fetch_indicator_data call's cache MISSES into a single
    HTTP round trip — never changes per-country cache granularity, only how
    many real API calls it costs to fill it (see docs/decisions.md, ADR 64:
    this is deliberately NOT the same access pattern as the bulk path,
    which trades away per-country reuse for one shared-year write instead).

    Returns one RawWorldBankData per requested country_code, split from the
    combined response by countryiso3code — a country with genuinely no
    entries in range still gets an entry here (empty values,
    coverage_ratio 0.0), same as a solo fetch_indicator call would give it."""
    params: dict[str, str] = {"format": "json", "per_page": "1000"}
    if date_range:
        params["date"] = date_range
    if mrnev:
        params["mrnev"] = str(mrnev)

    country_selector = ";".join(sorted(country_codes))
    url = f"{BASE_URL}/country/{country_selector}/indicator/{indicator_code}"
    if timeout is None:
        timeout = (
            SERIES_TIMEOUT_SECONDS
            if len(country_codes) <= _POUCOS_PAISES
            else REQUEST_TIMEOUT_SECONDS
        )
    entries = await _request_entries(
        url,
        params,
        log_context={"indicator_code": indicator_code, "country_selector": country_selector},
        timeout=timeout,
    )

    by_country: dict[str, dict[str, float | None]] = {code: {} for code in country_codes}
    for entry in entries:
        code = _iso3_da_entrada(entry)
        if code in by_country:
            by_country[code][entry["date"]] = entry["value"]

    result: dict[str, RawWorldBankData] = {}
    for code, values in by_country.items():
        total = len(values)
        non_null = sum(1 for v in values.values() if v is not None)
        coverage_ratio = _coverage(non_null, total)
        years = sorted(int(y) for y, v in values.items() if v is not None)
        result[code] = {
            "indicator_code": indicator_code,
            "country_code": code,
            "values": values,
            "coverage_ratio": coverage_ratio,
            "first_year": years[0] if years else None,
            "last_year": years[-1] if years else None,
        }
    return result


# The four income groups come back with an EMPTY countryiso3code — only their
# two-character id ("XD" for HIC). Measured 2026-12-23 on the per-capita GHG series:
# the High income value (12.97) was in the response and dropped here, so the model
# was told "no value for the high-income group" (ADR 454).
_ISO3_DOS_GRUPOS_DE_RENDIMENTO = {"XD": "HIC", "XT": "UMC", "XN": "LMC", "XM": "LIC"}


def _iso3_da_entrada(entry: dict) -> str | None:
    return entry.get("countryiso3code") or _ISO3_DOS_GRUPOS_DE_RENDIMENTO.get(
        (entry.get("country") or {}).get("id")
    )


def _cache_key(
    indicator_code: str, country_code: str, date_range: str | None, mrnev: int | None = None
) -> str:
    # mrnev is part of the key on purpose — a "latest value only" response
    # and a full-history response for the same (country, indicator,
    # date_range) must never share a cache slot, or whichever one is
    # written first silently shadows the other on every later read.
    key = f"worldbank:{country_code}:{indicator_code}:{date_range or 'all'}"
    return f"{key}:mrnev{mrnev}" if mrnev else key


async def _gravar_cache(
    session, modelo: type[ApiCache] | type[BulkApiCache], *, cache_key: str, linha: dict
) -> None:
    """INSERT ... ON CONFLICT DO UPDATE (ADR 393).

    Two requests that both missed the cache used to INSERT the same key, and the
    second failed with IntegrityError. `linha` carries every column but the key;
    a conflict refreshes only `response` and `expires_at`, as the old UPDATE did."""
    stmt = pg_insert(modelo).values(cache_key=cache_key, **linha)
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=[modelo.cache_key],
            set_={"response": stmt.excluded.response, "expires_at": stmt.excluded.expires_at},
        )
    )


def _guardar_snapshot(session, data: RawWorldBankData) -> CachedWorldBankData:
    """Adds the DataSnapshot for a fresh fetch and returns the cache payload."""
    snapshot_id = uuid.uuid4()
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
    return {**data, "cache_hit": False, "data_snapshot_id": str(snapshot_id)}


async def get_cached_or_fetch(
    indicator_code: str,
    country_code: str,
    *,
    date_range: str | None = None,
    mrnev: int | None = None,
) -> CachedWorldBankData:
    """Redis (hot, native TTL, 24h) -> Postgres api_cache (expires_at
    checked manually — Postgres has no native TTL, the row just sits until
    overwritten, 7d) -> real API. Postgres is the safety net for Redis's
    volume-less restarts."""
    cache_key = _cache_key(indicator_code, country_code, date_range, mrnev)

    cached_raw = await get_redis().get(cache_key) if cache_enabled() else None
    if cached_raw is not None:
        cached: CachedWorldBankData = json.loads(cached_raw)
        cached["cache_hit"] = True
        return cached

    session_factory = get_session_factory()
    if cache_enabled():
        async with session_factory() as session:
            now = datetime.now(UTC)
            existing = await session.scalar(select(ApiCache).where(ApiCache.cache_key == cache_key))
        if existing is not None and existing.expires_at > now:
            # Read-only: never touch existing.expires_at or commit here —
            # serving a cache hit must not extend the row's Postgres
            # validity. Redis's TTL is capped to whatever's left in
            # Postgres, never the full 24h, so it never promises more
            # freshness than the source still guarantees.
            result: CachedWorldBankData = {**existing.response, "cache_hit": True}
            ttl_remaining = max(int((existing.expires_at - now).total_seconds()), 1)
            await get_redis().set(
                cache_key, json.dumps(result), ex=min(REDIS_CACHE_TTL_SECONDS, ttl_remaining)
            )
            return result

    # Fetched with no session open (ADR 393): a session held across the HTTP
    # retries kept a pooled connection busy for the whole call.
    data = await fetch_indicator(indicator_code, country_code, date_range=date_range, mrnev=mrnev)
    async with session_factory() as session:
        result = _guardar_snapshot(session, data)
        await _gravar_cache(
            session,
            ApiCache,
            cache_key=cache_key,
            linha={
                "indicator_code": indicator_code,
                "country_code": country_code,
                "response": dict(result),
                "expires_at": datetime.now(UTC) + timedelta(seconds=POSTGRES_CACHE_TTL_SECONDS),
            },
        )
        await session.commit()

    await get_redis().set(cache_key, json.dumps(result), ex=REDIS_CACHE_TTL_SECONDS)
    return result


async def get_cached_or_fetch_many(
    indicator_code: str,
    country_codes: list[str],
    *,
    date_range: str | None = None,
    mrnev: int | None = None,
) -> list[CachedWorldBankData]:
    """Same cache/durability contract as get_cached_or_fetch, per country —
    Redis -> Postgres api_cache -> API, one DataSnapshot/api_cache row per
    country either way, so a later single-country lookup (or a different
    combination of countries) still hits cache exactly as before. The only
    difference: whichever countries are genuinely missing from BOTH cache
    tiers are fetched in a SINGLE combined API call (fetch_indicator_multi)
    instead of one call per country. Returns results in the same order as
    country_codes."""
    cache_keys = {
        code: _cache_key(indicator_code, code, date_range, mrnev) for code in country_codes
    }

    redis = get_redis()
    results: dict[str, CachedWorldBankData] = {}
    missing_after_redis: list[str] = []
    for code in country_codes:
        cached_raw = await redis.get(cache_keys[code]) if cache_enabled() else None
        if cached_raw is not None:
            cached: CachedWorldBankData = json.loads(cached_raw)
            cached["cache_hit"] = True
            results[code] = cached
        else:
            missing_after_redis.append(code)

    if not missing_after_redis:
        return [results[code] for code in country_codes]

    session_factory = get_session_factory()
    still_missing = list(missing_after_redis)
    if cache_enabled():
        # The Postgres tier obeys CACHE_ENABLED like the other two paths. It
        # did not, here: with reading switched off for an evaluation, a
        # multi-country fetch was still served from rows up to 7 days old
        # (ADR 393).
        async with session_factory() as session:
            now = datetime.now(UTC)
            existing_rows = (
                await session.scalars(
                    select(ApiCache).where(
                        ApiCache.cache_key.in_(cache_keys[code] for code in missing_after_redis)
                    )
                )
            ).all()
        existing_by_key = {row.cache_key: row for row in existing_rows}
        still_missing = []
        for code in missing_after_redis:
            existing = existing_by_key.get(cache_keys[code])
            if existing is not None and existing.expires_at > now:
                # Read-only, same discipline as get_cached_or_fetch: never
                # extend existing.expires_at here, cap Redis TTL to what's
                # left in Postgres.
                result: CachedWorldBankData = {**existing.response, "cache_hit": True}
                results[code] = result
                ttl_remaining = max(int((existing.expires_at - now).total_seconds()), 1)
                await redis.set(
                    cache_keys[code],
                    json.dumps(result),
                    ex=min(REDIS_CACHE_TTL_SECONDS, ttl_remaining),
                )
            else:
                still_missing.append(code)

    if still_missing:
        # No session open during the HTTP call, and Redis written only after
        # the commit, so it never holds a snapshot id Postgres lacks (ADR 393).
        fetched = await fetch_indicator_multi(
            indicator_code, still_missing, date_range=date_range, mrnev=mrnev
        )
        expires_at = datetime.now(UTC) + timedelta(seconds=POSTGRES_CACHE_TTL_SECONDS)
        async with session_factory() as session:
            for code in still_missing:
                result = _guardar_snapshot(session, fetched[code])
                await _gravar_cache(
                    session,
                    ApiCache,
                    cache_key=cache_keys[code],
                    linha={
                        "indicator_code": indicator_code,
                        "country_code": code,
                        "response": dict(result),
                        "expires_at": expires_at,
                    },
                )
                results[code] = result
            await session.commit()
        for code in still_missing:
            await redis.set(cache_keys[code], json.dumps(results[code]), ex=REDIS_CACHE_TTL_SECONDS)

    return [results[code] for code in country_codes]


# One indicator, many countries in a single call (country=all or a
# ';'-joined list). Limited to a recent year window rather than full
# history — 217 countries × full history would be a huge response just to
# pick one year.
BULK_YEAR_WINDOW = 10


def _bulk_country_selector(country_codes: list[str] | None) -> str:
    return "all" if country_codes is None else ";".join(sorted(country_codes))


# Larger payload (up to ~217 countries x 10 years) needs more time than
# the per-country REQUEST_TIMEOUT_SECONDS (3s).
BULK_REQUEST_TIMEOUT_SECONDS = 15.0


async def fetch_indicator_bulk(
    indicator_code: str,
    country_codes: list[str] | None,
    *,
    requested_year: int | None = None,
    timeout: float = BULK_REQUEST_TIMEOUT_SECONDS,
) -> dict[int, dict[str, float | None]]:
    """country_codes=None -> 'all'. Returns {year: {country_code: value}}
    for the last BULK_YEAR_WINDOW years by default (picking the "common
    year" is _pick_common_year's job, not this function's), or just the
    REQUESTED year when `requested_year` is given — otherwise a year
    outside the 10-year window (old history or future, e.g. 2030) would
    never even be requested from the API, making it indistinguishable from
    "doesn't exist"."""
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


def _coverage(non_null: int, total: int) -> float:
    """Fraction of years in the series that have a value, to 3 decimals.

    Rounded at the single point where it is computed, so the snapshot, the
    cache, the bundle and the model all hold the SAME number — rounding it
    later, for display only, would create two versions of one value, which
    is exactly what the server-only-keys rule exists to avoid. The
    precision lost is spurious: this is a ratio of counted years (17/33),
    and 0.5151515151515151 reached a user verbatim before this (ADR 92).
    """
    return round(non_null / total, 3) if total else 0.0


def _pick_common_year(
    by_year: dict[int, dict[str, float | None]],
    requested_codes: list[str],
    *,
    requested_year: int | None = None,
    require_all: bool = False,
) -> tuple[int | None, dict[str, float | None], float]:
    """The requested year if given, otherwise the single most recent year
    present in `by_year` — never a search across the window for whichever
    year happens to have the BEST coverage. A silent "best coverage" search
    could quietly prefer an older, more complete year over the true latest
    one just because fewer countries had reported yet — the newest year's
    real (possibly low) coverage_ratio is reported instead, missing
    countries visible rather than papered over by reaching backwards
    (invariant #4: missing data is reported, never inferred).

    Same "never substitute" guarantee either way: when `requested_year` is
    given but absent from `by_year` (e.g. a future year), returns that year
    with coverage_ratio 0.0 rather than falling back to a different one —
    a requested year with no data must stay distinguishable from "no year
    requested".

    O "mais recente" é o mais recente com ALGUM valor, e essa distinção não é
    um recuo pela cobertura. A API devolve linhas para o ano corrente com
    `value: null` muito antes de alguém reportar, e `max()` escolhia-as:
    medido (ADR 182), um pedido entre Vietname e Brasil sem ano explícito
    resolvia para 2025, devolvia cobertura 0.0 e o agente respondia que a
    série não tinha dados — com 2024 presente para os dois. Um ano em que
    NINGUÉM reportou não é o último ano da série, é uma linha vazia.

    A garantia do parágrafo anterior fica intacta: entre os anos que são anos
    com dados, toma-se o mais RECENTE e reporta-se a sua cobertura real, por
    baixa que seja — nunca se procura o de melhor cobertura.

    `require_all` é a exceção, e só para países NOMEADOS na pergunta (ADR 197).
    Nomear dois países é pedir DOIS valores: o último ano em que só um deles
    reportou não responde a nada, e foi exactamente o que o D-06 produziu —
    "não se pode calcular a diferença porque falta o dado da África do Sul", com
    a Polónia a ter 2024 e a África do Sul não, e 2023 presente para ambos. Não
    é recuar pela cobertura: é escolher o ano em que a comparação pedida EXISTE,
    e continua a reportar-se a cobertura real desse ano. Para uma região ou para
    o universo a regra não muda — ali a cobertura parcial é o retrato honesto, e
    exigir que os 27 da UE tenham todos reportado recuaria anos."""
    if requested_year is not None:
        year = requested_year
    else:
        com_dados = [
            ano
            for ano, valores in by_year.items()
            if any(valores.get(code) is not None for code in requested_codes)
        ]
        completos = [
            ano
            for ano in com_dados
            if all(by_year[ano].get(code) is not None for code in requested_codes)
        ]
        if require_all and completos:
            year = max(completos)
        else:
            year = max(com_dados) if com_dados else None
    if year is None:
        return None, {}, 0.0
    year_values = by_year.get(year, {})
    non_null = sum(1 for code in requested_codes if year_values.get(code) is not None)
    ratio = non_null / len(requested_codes) if requested_codes else 0.0
    return year, year_values, ratio


async def get_cached_or_fetch_bulk(
    indicator_code: str,
    country_codes: list[str] | None,
    *,
    requested_year: int | None = None,
    require_all: bool = False,
) -> tuple[dict[str, float | None], int | None, float, bool, str | None]:
    """Redis (hot, 24h) -> Postgres bulk_api_cache (durable read tier, 7d,
    mirrors the per-country get_cached_or_fetch cascade) -> real API.
    Returns (values per country, chosen year, coverage_ratio, cache_hit,
    data_snapshot_id). `BulkDataSnapshot` is a SEPARATE, append-only table
    from `bulk_api_cache` — one row per call that actually reaches the API,
    never one per country (which would reintroduce the N-write cost this
    whole bulk path exists to avoid), and never read back to serve a
    request, only via `data_snapshot_id` for lineage. `data_snapshot_id`
    rides inside both the Redis and Postgres cache payloads, so a cache hit
    at either tier still returns the id of the snapshot that produced it.

    `requested_year` forces the returned year to be exactly that one —
    never _pick_common_year's automatic choice — and is part of the cache
    key, so a request for 2030 never serves or pollutes the default
    "latest year" cache entry, or vice versa."""
    country_selector = _bulk_country_selector(country_codes)
    # `require_all` entra na CHAVE: muda o ano devolvido, pelo que servir uma
    # entrada da outra regra daria o ano errado a partir do cache (ADR 197).
    sufixo = ":all" if require_all else ""
    cache_key = (
        f"worldbank:bulk:{country_selector}:{indicator_code}:{requested_year or 'latest'}{sufixo}"
    )

    cached_raw = await get_redis().get(cache_key) if cache_enabled() else None
    if cached_raw is not None:
        cached = json.loads(cached_raw)
        return (
            cached["values"],
            cached["year"],
            cached["coverage_ratio"],
            True,
            cached.get("data_snapshot_id"),
        )

    session_factory = get_session_factory()
    if cache_enabled():
        async with session_factory() as session:
            now = datetime.now(UTC)
            existing = await session.scalar(
                select(BulkApiCache).where(BulkApiCache.cache_key == cache_key)
            )
        if existing is not None and existing.expires_at > now:
            # Read-only, same discipline as get_cached_or_fetch: never
            # extend existing.expires_at here, and cap the Redis TTL to
            # whatever validity is left in Postgres — a cache hit must
            # never promise more freshness than the source still guarantees.
            result = existing.response
            ttl_remaining = max(int((existing.expires_at - now).total_seconds()), 1)
            await get_redis().set(
                cache_key, json.dumps(result), ex=min(REDIS_CACHE_TTL_SECONDS, ttl_remaining)
            )
            return (
                result["values"],
                result["year"],
                result["coverage_ratio"],
                True,
                result.get("data_snapshot_id"),
            )

    by_year = await fetch_indicator_bulk(
        indicator_code, country_codes, requested_year=requested_year
    )
    if country_codes is not None:
        requested_codes = country_codes
    else:
        requested_codes = sorted({code for values in by_year.values() for code in values})
    year, values, coverage_ratio = _pick_common_year(
        by_year, requested_codes, requested_year=requested_year, require_all=require_all
    )

    # year is None only when by_year is entirely empty (no data at all
    # for this indicator, any year) — nothing to make reproducible in
    # that case, so neither table is written and data_snapshot_id stays
    # None, same "genuinely nothing here" semantics as
    # coverage_ratio == 0.0 elsewhere in this module.
    data_snapshot_id: str | None = None
    result = {
        "values": values,
        "year": year,
        "coverage_ratio": coverage_ratio,
        "data_snapshot_id": None,
    }
    if year is not None:
        snapshot_id = uuid.uuid4()
        data_snapshot_id = str(snapshot_id)
        result["data_snapshot_id"] = data_snapshot_id
        async with session_factory() as session:
            session.add(
                BulkDataSnapshot(
                    id=snapshot_id,
                    indicator_code=indicator_code,
                    year=year,
                    values=values,
                    coverage_ratio=coverage_ratio,
                )
            )
            await _gravar_cache(
                session,
                BulkApiCache,
                cache_key=cache_key,
                linha={
                    "indicator_code": indicator_code,
                    "country_selector": country_selector,
                    "response": dict(result),
                    "expires_at": datetime.now(UTC) + timedelta(seconds=POSTGRES_CACHE_TTL_SECONDS),
                },
            )
            await session.commit()

    await get_redis().set(cache_key, json.dumps(result), ex=REDIS_CACHE_TTL_SECONDS)
    return values, year, coverage_ratio, False, data_snapshot_id


async def list_catalog_codes() -> list[str]:
    """All indicator_catalog codes — used by the per-country catalog
    survey. No `country=all`-equivalent shortcut in this direction (the
    API is per-indicator); walking the whole catalog (cached afterwards)
    is the accepted cost. Topic filtering would reduce this but isn't
    implemented."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        rows = (await session.scalars(select(IndicatorCatalog.indicator_code))).all()
    return list(rows)


# Rich-metadata field names -> IndicatorCatalog column. "Othernotes" is
# where WGI indicators' methodology actually lives (they have no
# Statisticalconceptandmethodology) — a SEPARATE field, not a synonym: some
# indicators (e.g. SI.POV.GINI) have both populated with different content,
# never merged here.
_RICH_METADATA_FIELDS = {
    "Longdefinition": "long_definition",
    "Periodicity": "periodicity",
    "Aggregationmethod": "aggregation_method",
    "Developmentrelevance": "development_relevance",
    "Limitationsandexceptions": "limitations_and_exceptions",
    "Statisticalconceptandmethodology": "statistical_methodology",
    "Othernotes": "other_notes",
}


async def fetch_indicator_metadata(indicator_code: str, source_id: str) -> dict[str, str] | None:
    """Richer metadata endpoint — 14 fields per indicator (methodology,
    long definition, periodicity, ...) vs. the 4 useful ones on the main
    /v2/indicator/{code} endpoint. source_id is NEVER fixed — it varies
    per indicator (confirmed live: 3 for WGI indicators, 57 for others) —
    and must come from that indicator's own /v2/indicator/{code} response
    (field source.id), read by the caller (ingest_indicator_catalog).

    Unlike the main endpoint, an invalid (source_id, indicator_code) pair
    returns XML with a 200 status, not the usual JSON error shape —
    `.json()` raises JSONDecodeError. That, an unexpected response shape,
    and a network/HTTP failure (API down, timeout, 5xx) all return None —
    "couldn't tell", never propagated, but also never confused with a
    confirmed empty answer. The caller must not overwrite already-known
    rich fields with None just because this call failed this once; {} is
    reserved for a well-formed response that genuinely has nothing
    populated."""
    url = f"{BASE_URL}/en/sources/{source_id}/series/{indicator_code}/metadata"
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
            resp = await client.get(url, params={"format": "json"})
            resp.raise_for_status()
        payload = resp.json()
    except (httpx.HTTPError, json.JSONDecodeError) as exc:
        logger.warning(
            "worldbank_rich_metadata_not_found",
            extra={"indicator_code": indicator_code, "source_id": source_id, "error": str(exc)},
        )
        return None

    try:
        metatype = payload["source"][0]["concept"][0]["variable"][0]["metatype"]
    except (KeyError, IndexError):
        logger.warning(
            "worldbank_rich_metadata_shape_unexpected",
            extra={"indicator_code": indicator_code, "source_id": source_id},
        )
        return None

    return {item["id"]: item["value"] for item in metatype if item.get("value")}


async def ingest_indicator_catalog(indicator_codes: list[str], *, role: str = "esg") -> None:
    """Pulls metadata from /v2/indicator/{code} plus the richer metadata
    endpoint (fetch_indicator_metadata), and upserts into
    indicator_catalog. indicator_codes is the FULL desired catalog FOR THAT
    ROLE, not a partial patch — this is a reconciliation, not just an upsert.

    Two cases delete a row: the API itself reports it archived/invalid
    (checked per code, above), or the code simply isn't in indicator_codes
    anymore (checked once at the end, below) — the second case is what a
    curated code dropping out of scripts/esg_indicators.json looks like.
    Without it, an orphaned row stays resolvable by the agent (and, via
    the Qdrant sync that reads this table afterward, in semantic search
    too) forever, never refreshed, never removed on its own.

    **A reconciliação é por PAPEL, e é por isso que o parâmetro existe** (ADR
    177). Sem ele, sincronizar os 80 indicadores ESG apagava os denominadores no
    dia seguinte — eles não estão, nem devem estar, no `esg_indicators.json`.
    Cada lista reconcilia o seu próprio conjunto e não vê o do outro."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        for code in indicator_codes:
            try:
                async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
                    resp = await client.get(
                        f"{BASE_URL}/indicator/{code}", params={"format": "json"}
                    )
                    resp.raise_for_status()
                payload = resp.json()
            except httpx.HTTPError as exc:
                # API down/timeout/5xx for this one code — never confused
                # with "archived" (that requires a successful response in
                # the not-found shape, checked below). Left untouched,
                # retried next sync; never aborts the codes still to come.
                logger.warning(
                    "worldbank_catalog_sync_failed",
                    extra={"indicator_code": code, "error": str(exc)},
                )
                continue

            if len(payload) == 1:
                existing = await session.scalar(
                    select(IndicatorCatalog).where(IndicatorCatalog.indicator_code == code)
                )
                if existing:
                    await session.delete(existing)
                    logger.warning(
                        "worldbank_catalog_indicator_archived_removed",
                        extra={"indicator_code": code},
                    )
                else:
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
            # rich is None only when that call failed (network/shape) — skip
            # touching the rich columns entirely rather than overwrite an
            # existing row's already-known values with None over a transient
            # blip. {} (a well-formed but empty response) is a confirmed
            # "no metadata" answer and does overwrite, same as before.
            rich_fields = (
                {column: rich.get(key) for key, column in _RICH_METADATA_FIELDS.items()}
                if rich is not None
                else {}
            )

            existing = await session.scalar(
                select(IndicatorCatalog).where(IndicatorCatalog.indicator_code == code)
            )
            if existing:
                existing.role = role
                existing.name = meta["name"]
                existing.unit = meta.get("unit") or None
                existing.source_note = meta.get("sourceNote")
                existing.source_organization = meta.get("sourceOrganization")
                existing.topics = meta.get("topics")
                for column, value in rich_fields.items():
                    setattr(existing, column, value)
                # Only advances when BOTH calls succeeded this cycle — a row
                # that drops off indicator_codes entirely is deleted by the
                # reconciliation below, never left with a stale timestamp, so
                # a lagging last_synced_at here unambiguously means "still in
                # the list, but syncing something about it keeps failing".
                if rich is not None:
                    existing.last_synced_at = datetime.now(UTC)
            else:
                session.add(
                    IndicatorCatalog(
                        indicator_code=code,
                        role=role,
                        name=meta["name"],
                        unit=meta.get("unit") or None,
                        source_note=meta.get("sourceNote"),
                        source_organization=meta.get("sourceOrganization"),
                        topics=meta.get("topics"),
                        **rich_fields,
                    )
                )
            logger.info("worldbank_catalog_synced", extra={"indicator_code": code})

        orphaned = await session.scalars(
            select(IndicatorCatalog)
            .where(IndicatorCatalog.role == role)
            .where(IndicatorCatalog.indicator_code.notin_(indicator_codes))
        )
        for row in orphaned:
            logger.warning(
                "worldbank_catalog_indicator_dropped_from_list",
                extra={"indicator_code": row.indicator_code, "role": role},
            )
            await session.delete(row)

        await session.commit()

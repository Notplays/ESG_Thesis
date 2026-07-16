---
name: worldbank-api
description: World Bank Indicators API (v2) — endpoint structure, response shape, null/error handling, and the gotchas that matter for src/tools/worldbank.py (Fase 1.6, IMPLEMENTATION_PLAN.md). Read before implementing fetch_indicator/get_cached_or_fetch, the Alembic indicator_catalog migration, or anything touching coverage_ratio.
---

# World Bank Indicators API (v2)

Verified live against `api.worldbank.org` on 2026-07-16 — the fields below are
observed responses, not documentation paraphrase. No API key, no auth header,
no rate-limit header of any kind was returned; treat it as a best-effort
public API and lean on the retry/timeout budget already fixed in the
proposal (§5.14: WB API 3s×3).

## Base URL and endpoint shapes

```
https://api.worldbank.org/v2/country/{country}/indicator/{indicator}?format=json
```

- `{country}`: accepts **either** ISO2 (`BR`) or ISO3 (`BRA`); `all` for every
  country; `;`-joined list for several (`BR;AR;CL`, logical OR here, not AND).
- `{indicator}`: dotted WDI code (`SP.POP.TOTL`, `NY.GDP.MKTP.CD`). Max 60
  indicators per call, `;`-joined; combined URL length capped ~4000 chars —
  batch large multi-indicator pulls.
- Always pass `format=json` — default is XML.

Other endpoints used by this project:
- `/v2/indicator/{code}?format=json` — indicator **metadata**: `name`,
  `unit`, `sourceNote` (the long description), `sourceOrganization`,
  `topics` (list of `{id, value}` themes). This is what feeds the
  `indicator_catalog` migration (Fase 1.2) — `sourceNote` is the closest
  thing to a "description" field, there is no separate short description.
- `/v2/country/{code}?format=json` — country metadata: `id` (ISO3),
  `iso2Code`, `name`, `region`, `incomeLevel`, `capitalCity`, lat/long.
- `/v2/topic?format=json` — the 21 generic WDI topics (`Climate Change`,
  `Environment`, ...). **This is not the same thing as the Sovereign ESG
  Data Portal's curated ~60-71 indicator / ~17 theme set** — see gotcha
  below.

## Query parameters that matter here

| Param | Purpose | Notes |
|---|---|---|
| `date` | year, or range `2015:2022` | proposal needs `first/last_year` on `RawDataBundle` — this is how you bound the range |
| `per_page` | page size, default 50 | set explicitly; don't rely on the default |
| `page` | pagination | check `pages` in the metadata object, loop until exhausted |
| `mrv` | N most recent values (any, incl. null) | |
| `mrnev` | N most recent **non-empty** values | useful for "latest known value" lookups without walking nulls yourself |
| `gapfill` | `Y` backfills gaps from earlier periods | proposal explicitly wants missing data **reported, never inferred** (invariant #4, CLAUDE.md) — do not use `gapfill=Y` in the serving path |

## Response shape (the part that actually needs care)

Successful response is a **2-element top-level array**: `[metadata, data]`.

```json
[
  {"page": 1, "pages": 1, "per_page": 20, "total": 3, "sourceid": "2", "lastupdated": "2026-07-13"},
  [
    {
      "indicator": {"id": "SP.POP.TOTL", "value": "Population, total"},
      "country": {"id": "BR", "value": "Brazil"},
      "countryiso3code": "BRA",
      "date": "2022",
      "value": 210306415,
      "unit": "",
      "obs_status": "",
      "decimal": 0
    }
  ]
]
```

Country code duality: request accepts ISO2 or ISO3, but the **response
always carries both** — `country.id` is ISO2, `countryiso3code` is ISO3.
Pick one as your canonical `country_code` for `LineageEntry`/snapshots and
normalize on ingest; don't let both forms leak into the DB.

### Null handling — this is the one that feeds `coverage_ratio` directly

Verified against `country/PRK/indicator/NY.GDP.MKTP.CD?date=2018:2023`
(North Korea has real gaps): a year with no data still gets an entry in the
array, with **`"value": null`** (JSON null, not `0`, not `""`, not an
absent key). `coverage_ratio` = `count(value is not null) / count(*)` over
the requested date range — the row count already equals the number of years
requested, you don't need to reconstruct the year sequence yourself.

If the range has **zero data at all** (e.g., a nonsense future date), the
data element is `null` itself, not an empty list, and the metadata degrades
to `{"page": 0, "pages": 0, "per_page": 0, "total": 0, "sourceid": null,
"lastupdated": null}`. Check `data is None` before iterating, not just
`len(data) == 0`.

### Error responses — different shape entirely, easy to mis-parse

Invalid country, invalid/archived indicator, malformed param — all come
back as a **1-element array wrapping a `message` list**, no data array at
all:

```json
[{"message": [{"id": "175", "key": "Invalid format",
               "value": "The indicator was not found. It may have been deleted or archived."}]}]
```

`null_checks` in `fetch_indicator` needs to branch on **array length** first
(`len(response) == 1` → error path, parse `response[0]["message"]`) before
ever touching `response[1]` — indexing straight into `[1]` on an error
response raises `IndexError`, not a clean "no data" you can report per
invariant #4.

## Gotcha found while writing this skill (affects the thesis document itself)

**`EN.ATM.CO2E.PC` — the exact indicator code used in the proposal's H4
example (`docs/thesis/proposta_v10_1.md`, "pegada de carbono" → EN.ATM.CO2E.PC)
— is archived/deleted server-side as of 2026-07-16**, confirmed live:

```
GET /v2/country/BR/indicator/EN.ATM.CO2E.PC?format=json
→ [{"message": [{"id": "175", "key": "Invalid format",
                  "value": "The indicator was not found. It may have been deleted or archived."}]}]
```

World Bank periodically retires/renames CO2 indicators (methodology moved
to newer sources). Before the Fase 2 H4 golden-dataset work locks this
example in, re-verify it resolves to a live code — the archival itself is
good material for the `unresolvable_indicator` failure taxonomy (§5.9) if
you want to keep it as a deliberately-broken test case, but it should be a
**documented, deliberate** choice, not an accident inherited from the
proposal text. Flag to David before touching §H4 wording.

## Sovereign ESG Data Portal ≠ a separate API

The proposal's "~60 indicadores em 17 temas" (Sovereign ESG Data Portal,
`esgdata.worldbank.org`) is a **curated editorial subset**, not a distinct
API surface. `/v2/topic/{id}/indicator` only exposes the 21 generic WDI
topics (e.g. topic 19 "Climate Change" alone has 82 indicators — far more,
and differently grouped, than the ESG portal's ~60). There is no single API
call that returns "the ESG portal's indicator list with its 17 themes."

Practical consequence for the Fase 2 "Scan Tipo A" (½ day, IMPLEMENTATION_PLAN.md
§FASE 2.7) and for seeding `indicator_catalog`: the ~60 indicator codes
themselves have to be sourced from the ESG portal's own published framework
(`datatopics.worldbank.org/esg/framework.html`) or its indicator picker, as
a **hardcoded list** you maintain in this repo (e.g.
`src/ingestion/vocab.py` or a seed fixture) — then each code is fetched
individually through the standard `/v2/indicator/{code}` and
`/v2/country/{c}/indicator/{code}` endpoints documented above. Don't spend
time hunting for an "ESG-specific" endpoint; it doesn't exist.

## Caching signal already built into the HTTP response

Responses come back with `Cache-Control: public, max-age=~28 days` and a
real `Last-Modified`. This lines up with the proposal's own TTL policy
(§5.14: WB API 24h in Redis, historical data no expiration) — the 24h TTL
is a deliberate project choice to catch mid-cycle revisions sooner than the
API's own cache header would, not a value forced by the API. Don't loosen
it to match the API's 28-day header.

## Minimal implementation checklist for `src/tools/worldbank.py`

1. `format=json` always; explicit `per_page`; loop on `page`/`pages` from
   the metadata element for anything that might paginate.
2. Branch on response shape **before** indexing: `len(resp) == 1` → error
   (`resp[0]["message"]`) → map to `unresolvable_indicator` or similar
   failure taxonomy entry, never raise unhandled.
3. `resp[1] is None` → zero coverage, not an exception.
4. Per-row `value is None` → counts against `coverage_ratio`, not a parse
   failure.
5. Normalize country code to one form (pick ISO3 — matches `countryiso3code`
   and is what most lineage/snapshot examples in the proposal use) before
   it touches Redis cache keys or `data_snapshots`.
6. Retry policy: transient (timeout/5xx) → proposal's fixed 3s×3 budget;
   the 1-element `message` error shape is **not** transient — don't retry a
   genuinely archived/invalid indicator, report it immediately.
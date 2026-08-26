"""Exact/fuzzy layer of the hybrid resolution cascade for indicators and
countries: exact (code or name, case-insensitive) -> fuzzy (rapidfuzz on
the name) -> provisional thresholds (score>=0.85, margin>=0.10). Indicators
have a third, semantic level (Qdrant, in tools_registry.py) for vague or
cross-lingual phrasing; countries stay exact/fuzzy only — a genuine
ambiguity like "Congo" (DRC vs. Republic of Congo) goes to clarification
rather than a semantic tiebreaker.

Countries are loaded from a static file (scripts/countries.json), cached
once per process. Exact matching covers both name and code, and countries
also get ISO2 as an alias (the API returns both).

The fuzzy scorer is rapidfuzz's `partial_ratio`, chosen after trying (and
rejecting) two alternatives live:
- `WRatio` false-positived a full CO2 question against an unrelated water-
  stress indicator (saturates when the two strings differ a lot in length).
- `token_set_ratio` fixed that but broke "Congo, Dem. Rep." vs. "Congo,
  Rep." — the extra words penalize the correct candidate enough that
  neither survives the top-k.
- `partial_ratio` avoids both, but has its own failure mode: very short
  country names (e.g. "Togo") can score higher than the correct longer
  match purely from character-alignment coincidence inside a long,
  unrelated sentence. A layer runs BEFORE fuzzy to compensate: if all of a
  candidate's significant words (>=4 letters) appear as whole-word
  substrings in the query, it gets an automatic score of 1.0.

Two more fixes, found via manual testing across ~40 varied PT/EN questions:
1. Country names with no similarity to English ("Itália", "Alemanha") never
   resolved via substring or fuzzy-against-English. Each country now has a
   list of name variants (EN + PT); matching takes the best score across
   all of them.
2. An exact indicator code only matched when it was the WHOLE query — once
   embedded in a longer sentence it fell through to fuzzy and failed.
   Indicator codes have a distinctive format (uppercase, dotted) unlikely
   to appear by coincidence in free text, so only indicators get literal
   substring code detection, not the shorter, collision-prone country codes.

Multi-entity support (`resolve_*_mentions`, e.g. "compare Brazil and
India"): literal substring hits are grouped by SHARED significant words —
candidates matching on the same word compete for one mention (e.g. "Congo"
-> COD and COG, genuinely ambiguous); candidates matching on disjoint words
are distinct, separately-resolved mentions. The original
`resolve_indicator`/`resolve_country` (single implicit mention) are
unchanged and still used wherever only "best candidate" matters.
"""

import json
import re
from pathlib import Path
from typing import Literal, NamedTuple

from babel import Locale, UnknownLocaleError
from rapidfuzz import fuzz
from sqlalchemy import select

from src.api.db import get_session_factory
from src.i18n.catalog import SUPPORTED_LOCALES
from src.models.db import IndicatorCatalog

COUNTRIES_PATH = Path(__file__).resolve().parent.parent.parent / "scripts" / "countries.json"

SCORE_THRESHOLD = 0.85
MARGIN_THRESHOLD = 0.10

_countries_cache: dict[str, tuple[str, str]] | None = None  # alias -> (code, display_name)
_countries_variants_cache: dict[str, list[str]] | None = None  # code -> [name, name_pt]
_countries_iso2_cache: dict[str, str] | None = None  # code -> iso2, for localized_country_name


class ScoredMatch(NamedTuple):
    code: str
    name: str
    score: float
    method: Literal["exact", "fuzzy", "semantic"]


# Words that don't literally match "name"/"name_pt" because they're a
# different grammatical form (adjective vs. noun — "mundial" vs. "Mundo").
_EXTRA_ALIASES: dict[str, list[str]] = {"WLD": ["mundial"]}

# Localized country names for every catalog-supported locale beyond EN/PT
# (ADR 58), sourced from Babel's CLDR territory data — already a direct
# dependency, no hand-curated translation needed. Unlike indicators, country
# names are unique proper nouns with near-zero collision risk across
# languages ("Allemagne" doesn't plausibly fuzzy-match a DIFFERENT country),
# so adding these as extra FUZZY variants is safe even without per-language
# evaluation. They are deliberately NOT added to the exact-match `aliases`
# dict, though: CLDR data isn't consistent about qualifying ambiguous names
# (Babel's Spanish locale maps bare "Congo" to Republic of Congo only, no
# "Dem. Rep." qualifier) — an exact alias short-circuits _rank() and returns
# a single confident match, which would have silently broken the genuine
# COD/COG ambiguity this module deliberately routes to clarification (see
# module docstring). As a fuzzy variant it only ever competes for score,
# never short-circuits. Parsed once, not per country, to keep
# _load_countries() a one-time cost.
_LOCALES_FOR_COUNTRY_NAMES = [Locale.parse(loc) for loc in sorted(SUPPORTED_LOCALES)]


def _load_countries() -> tuple[dict[str, tuple[str, str]], dict[str, list[str]]]:
    global _countries_cache, _countries_variants_cache, _countries_iso2_cache
    if _countries_cache is None:
        raw: dict[str, dict[str, str]] = json.loads(COUNTRIES_PATH.read_text())
        aliases: dict[str, tuple[str, str]] = {}
        variants: dict[str, list[str]] = {}
        iso2_by_code: dict[str, str] = {}
        for code, entry in raw.items():
            name, name_pt, iso2 = entry["name"], entry["name_pt"], entry["iso2"]
            iso2_by_code[code] = iso2
            aliases[code.upper()] = (code, name)
            aliases[iso2.upper()] = (code, name)
            aliases[name.upper()] = (code, name)
            aliases[name_pt.upper()] = (code, name)
            variants[code] = [name] if name_pt == name else [name, name_pt]
            for extra in _EXTRA_ALIASES.get(code, []):
                aliases[extra.upper()] = (code, name)
                variants[code].append(extra)
            for locale in _LOCALES_FOR_COUNTRY_NAMES:
                localized = locale.territories.get(iso2)
                if localized and localized not in variants[code]:
                    variants[code].append(localized)
        _countries_cache = aliases
        _countries_variants_cache = variants
        _countries_iso2_cache = iso2_by_code
    return _countries_cache, _countries_variants_cache


def localized_country_name(code: str, locale: str | None) -> str:
    """Country display name in `locale`, via the same Babel/CLDR data used
    for fuzzy variants (ADR 58) — but looked up directly for exactly this
    one locale, not merged into the matching list. Display-only: matching
    itself never filters by locale (see module docstring), this only
    controls what a clarification option's label says. Falls back to the
    English canonical name when locale is None, unrecognized, or CLDR has
    no translation for this territory — never raises over a display
    label."""
    _, variants_by_code = _load_countries()
    fallback = variants_by_code[code][0]
    if locale is None:
        return fallback
    iso2 = _countries_iso2_cache[code]
    try:
        parsed_locale = Locale.parse(locale)
    except UnknownLocaleError:
        return fallback
    return parsed_locale.territories.get(iso2, fallback)
    return Locale.parse(locale).territories.get(iso2, fallback)


# Three exceptions to the >=4-letter significant-word filter, each found
# live: "sul"/"gdp"/"ppp" (3 letters) were needed to correctly distinguish
# real candidates ("GDP growth" wasn't matching without "gdp"; two GHG/GDP
# indicators were indistinguishable without "ppp") without introducing new
# collisions — confirmed by checking every existing indicator/country name
# containing these words.
_ALWAYS_SIGNIFICANT = {"sul", "gdp", "ppp"}

# partial_ratio (the fuzzy fallback) has no significant-word filter, only
# character alignment — a long shared substring like "per capita" can
# dominate the score and ignore the word that actually distinguishes the
# topic ("GDP"). Confirmed live: "GDP per capita" scored 0.846 against an
# unrelated energy-use indicator, close to the 0.85 auto-accept threshold,
# with "gdp" appearing nowhere in that candidate.
_MISSING_TOPIC_WORD_SCORE_CAP = 0.6  # provisional, needs calibration


def _significant_words(name: str) -> list[str]:
    """Words >=4 letters — ignores short/common words like "de"/"of"/"rep"
    that would cause false positives. Exception: _ALWAYS_SIGNIFICANT."""
    return [
        w for w in re.findall(r"[a-zà-ÿ]+", name.lower()) if len(w) >= 4 or w in _ALWAYS_SIGNIFICANT
    ]


def _has_substring_match(query_lower: str, name: str) -> bool:
    words = _significant_words(name)
    if not words:
        return False
    return all(re.search(rf"\b{re.escape(w)}\b", query_lower) for w in words)


def _missing_topic_word(query_lower: str, variants: list[str]) -> bool:
    """True if a word from _ALWAYS_SIGNIFICANT present in the query is
    absent from ALL of the candidate's variants.

    Restricted to _ALWAYS_SIGNIFICANT rather than every significant word in
    the query — the general version capped CORRECT candidates in full,
    code-switched sentences, since a real question rarely shares every
    >=4-letter word with an indicator's short name. _ALWAYS_SIGNIFICANT is
    curated specifically to anchor topic words, so it's the only safe set
    to use this way."""
    query_topic_words = {
        w for w in _ALWAYS_SIGNIFICANT if re.search(rf"\b{re.escape(w)}\b", query_lower)
    }
    if not query_topic_words:
        return False
    variant_words: set[str] = set()
    for variant in variants:
        variant_words.update(_significant_words(variant))
    return any(w not in variant_words for w in query_topic_words)


def _best_variant_score(query: str, query_lower: str, variants: list[str]) -> float:
    if any(_has_substring_match(query_lower, variant) for variant in variants):
        return 1.0
    score = max(fuzz.partial_ratio(query, variant) / 100.0 for variant in variants)
    if _missing_topic_word(query_lower, variants):
        return min(score, _MISSING_TOPIC_WORD_SCORE_CAP)
    return score


def _rank(
    query: str,
    variants_by_code: dict[str, list[str]],
    *,
    exact_aliases: dict[str, tuple[str, str]],
    top_k: int,
) -> list[ScoredMatch]:
    normalized_query = query.strip().upper()

    hit = exact_aliases.get(normalized_query)
    if hit is not None:
        code, name = hit
        return [ScoredMatch(code=code, name=name, score=1.0, method="exact")]

    query_lower = query.lower()
    scored = [
        ScoredMatch(
            code=code,
            name=variants[0],
            score=_best_variant_score(query, query_lower, variants),
            method="fuzzy",
        )
        for code, variants in variants_by_code.items()
    ]
    scored.sort(key=lambda m: m.score, reverse=True)
    return scored[:top_k]


async def resolve_indicator(query: str, *, top_k: int = 3) -> list[ScoredMatch]:
    session_factory = get_session_factory()
    async with session_factory() as session:
        rows = (await session.scalars(select(IndicatorCatalog))).all()
    names = {row.indicator_code: row.name for row in rows}
    exact_aliases = {code.upper(): (code, name) for code, name in names.items()}
    exact_aliases.update({name.upper(): (code, name) for code, name in names.items()})

    code_hits = _code_substring_matches(query, names)
    if code_hits:
        return [code_hits[0]]

    variants_by_code = {code: [name] for code, name in names.items()}
    return _rank(query, variants_by_code, exact_aliases=exact_aliases, top_k=top_k)


def resolve_country(query: str, *, top_k: int = 3) -> list[ScoredMatch]:
    exact_aliases, variants_by_code = _load_countries()
    return _rank(query, variants_by_code, exact_aliases=exact_aliases, top_k=top_k)


def country_names(codes: list[str]) -> dict[str, str]:
    """English name by ISO3 code, from the same cache as resolve_country —
    a direct lookup by already-known code, no query/matching involved."""
    _, variants_by_code = _load_countries()
    return {code: variants_by_code[code][0] for code in codes if code in variants_by_code}


def _code_substring_matches(query: str, codes: dict[str, str]) -> list[ScoredMatch]:
    query_upper = query.upper()
    return [
        ScoredMatch(code=code, name=name, score=1.0, method="exact")
        for code, name in codes.items()
        if code.upper() in query_upper
    ]


def _literal_hit_words(
    query_lower: str, variants_by_code: dict[str, list[str]]
) -> dict[str, set[str]]:
    """code -> the significant words that literally matched, from the
    first name variant that matched in full."""
    hits: dict[str, set[str]] = {}
    for code, variants in variants_by_code.items():
        for variant in variants:
            words = set(_significant_words(variant))
            if words and all(re.search(rf"\b{re.escape(w)}\b", query_lower) for w in words):
                hits[code] = words
                break
    return hits


def _cluster_by_shared_words(hits: dict[str, set[str]]) -> list[list[str]]:
    """Union-find: codes sharing >=1 word land in the same group (they
    compete for one mention, e.g. Congo); disjoint groups are distinct
    mentions in the query (e.g. Brazil and India)."""
    parent = {code: code for code in hits}

    def find(x: str) -> str:
        while parent[x] != x:
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    codes = list(hits)
    for i, code_a in enumerate(codes):
        for code_b in codes[i + 1 :]:
            if hits[code_a] & hits[code_b]:
                union(code_a, code_b)

    groups: dict[str, list[str]] = {}
    for code in codes:
        groups.setdefault(find(code), []).append(code)
    return list(groups.values())


def _detect_mentions(
    query: str,
    variants_by_code: dict[str, list[str]],
    *,
    exact_aliases: dict[str, tuple[str, str]],
    top_k: int,
) -> list[list[ScoredMatch]]:
    """Detects one or more distinct mentions in the query. With no literal
    hits, falls back to a single implicit mention via fuzzy (same as
    `_rank`). A group of 1 candidate is an unambiguous mention
    (method="exact"); a group of >1 is genuine ambiguity within that
    mention (method="fuzzy", tied 1.0 scores — is_confident() handles this
    correctly via margin).

    An entity misspelled next to one that matches literally must not
    silently disappear — confirmed live that "Brazil and Portgal" only
    returned Brazil, dropping the typo without any signal. After resolving
    literal hits, fuzzy runs over the still-uncaptured candidates; if the
    best one clears the normal threshold/margin, it's added as another
    confident mention."""
    normalized_query = query.strip().upper()
    hit = exact_aliases.get(normalized_query)
    if hit is not None:
        code, name = hit
        return [[ScoredMatch(code=code, name=name, score=1.0, method="exact")]]

    query_lower = query.lower()
    literal_hits = _literal_hit_words(query_lower, variants_by_code)

    if not literal_hits:
        return [_rank(query, variants_by_code, exact_aliases=exact_aliases, top_k=top_k)]

    mentions = []
    for group_codes in _cluster_by_shared_words(literal_hits):
        method = "exact" if len(group_codes) == 1 else "fuzzy"
        candidates = sorted(
            (
                ScoredMatch(code=code, name=variants_by_code[code][0], score=1.0, method=method)
                for code in group_codes
            ),
            key=lambda m: m.code,
        )
        mentions.append(candidates)

    remaining = {
        code: variants for code, variants in variants_by_code.items() if code not in literal_hits
    }
    if remaining:
        fuzzy_leftover = _rank(query, remaining, exact_aliases={}, top_k=top_k)
        if is_confident(fuzzy_leftover):
            mentions.append(fuzzy_leftover)

    return mentions


async def resolve_indicator_mentions(query: str, *, top_k: int = 3) -> list[list[ScoredMatch]]:
    """Like resolve_indicator, but detects multiple mentions — e.g. two
    indicator codes in the same question."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        rows = (await session.scalars(select(IndicatorCatalog))).all()
    names = {row.indicator_code: row.name for row in rows}
    exact_aliases = {code.upper(): (code, name) for code, name in names.items()}
    exact_aliases.update({name.upper(): (code, name) for code, name in names.items()})

    code_hits = _code_substring_matches(query, names)
    if code_hits:
        return [[hit] for hit in code_hits]

    variants_by_code = {code: [name] for code, name in names.items()}
    return _detect_mentions(query, variants_by_code, exact_aliases=exact_aliases, top_k=top_k)


def resolve_country_mentions(query: str, *, top_k: int = 3) -> list[list[ScoredMatch]]:
    """Like resolve_country, but detects multiple mentions — e.g. "compare
    Brazil and India" resolves both, no clarification needed."""
    exact_aliases, variants_by_code = _load_countries()
    return _detect_mentions(query, variants_by_code, exact_aliases=exact_aliases, top_k=top_k)


def _short_description(row: IndicatorCatalog) -> str | None:
    """First sentence of long_definition (falls back to source_note),
    capped at 200 chars. Cuts at the last WHOLE word before the limit,
    never mid-word — a blind [:200] slice was splitting words. Only meant
    to distinguish similar candidates in a clarification prompt, not a
    substitute for a real methodology answer."""
    text = row.long_definition or row.source_note
    if not text:
        return None
    first_sentence = text.split(". ", 1)[0].strip()
    if not first_sentence:
        return None
    if len(first_sentence) <= 200:
        if not first_sentence.endswith((".", "!", "?")):
            first_sentence += "."
        return first_sentence
    truncated = first_sentence[:200].rsplit(" ", 1)[0].rstrip(",;: ")
    return (truncated or first_sentence[:200]) + "..."


async def short_descriptions_for(codes: list[str]) -> dict[str, str | None]:
    """Only called when an indicator clarification is actually happening,
    never on every confident resolution — a single query for the handful
    of already-shortlisted candidates (top_k, typically 3), rather than
    enriching ScoredMatch inside resolve_indicator_mentions, which would
    pay this cost on every call even when no clarification is shown."""
    if not codes:
        return {}
    session_factory = get_session_factory()
    async with session_factory() as session:
        rows = (
            await session.scalars(
                select(IndicatorCatalog).where(IndicatorCatalog.indicator_code.in_(codes))
            )
        ).all()
    return {row.indicator_code: _short_description(row) for row in rows}


def is_confident(
    matches: list[ScoredMatch],
    *,
    score_threshold: float = SCORE_THRESHOLD,
    margin_threshold: float = MARGIN_THRESHOLD,
) -> bool:
    """Provisional thresholds: top match >=score_threshold AND margin over
    the runner-up >=margin_threshold. An "exact" match is always
    confident — there's no real competitor, margin doesn't apply. A list
    with 0 or 1 elements is never confident unless exact.

    score_threshold is configurable: 0.85 (calibrated for string
    similarity) is never reached by semantic (cosine similarity) scores on
    vague or cross-lingual queries — typically 0.3-0.78 even when the top
    result is clearly right. tools_registry.py uses a lower threshold for
    method="semantic" matches."""
    if not matches:
        return False
    if matches[0].method == "exact":
        return True
    if matches[0].score < score_threshold:
        return False
    if len(matches) == 1:
        return False
    return (matches[0].score - matches[1].score) >= margin_threshold

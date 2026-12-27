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

Multi-entity questions ("compare Brazil and India") are NOT split here —
that used to be a hand-rolled clustering step (group candidates by shared
significant words: same word competing = genuine ambiguity like "Congo",
disjoint words = distinct mentions), removed because segmenting free text
into entity mentions is exactly the kind of task an LLM generalizes at
far better than a word-overlap heuristic ever could, especially outside
PT/EN. The orchestrating agent now splits multi-entity questions into one
phrase per entity itself (tools_registry.py's tool schema takes a list),
and each phrase is resolved independently through `resolve_indicator`/
`resolve_country` below — a genuinely ambiguous single phrase like "Congo"
still resolves to two tied top candidates (is_confident() catches it via
margin), no clustering needed for that case either.
"""

import json
import re
import unicodedata
from functools import lru_cache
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
# Os nomes ingleses CORRENTES de países que o Banco Mundial escreve de outra
# forma (ADR 386). O Contextualizador traduz "Türkiye"/"Turquia" para "Turkey", e
# "Turkey" dava TUR 0.909 contra o Turquemenistão 0.833 — abaixo da margem de
# países, logo uma clarificação (HD-09). Medido sobre os nomes correntes: só estes
# cinco hesitavam; todos são inequívocos.
_EXTRA_ALIASES: dict[str, list[str]] = {
    "WLD": ["mundial"],
    "TUR": ["Turkey"],
    "SWZ": ["Swaziland"],
    "CZE": ["Czech Republic"],
    "CIV": ["Ivory Coast"],
    "TLS": ["East Timor"],
}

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
    # Um código DESCONHECIDO devolve-se a si mesmo. O docstring acima promete que
    # isto nunca levanta, e levantava: `variants_by_code[code][0]` dava KeyError.
    # Apanhado ao vivo (ADR 179) com 'LAC' — "Latin America & Caribbean", um
    # agregado do Banco Mundial que não é um país nosso — e o chamador era o
    # VERIFICADOR, sobre um código escrito pelo modelo. Um rótulo de
    # apresentação não pode matar um turno inteiro.
    variantes = variants_by_code.get(code)
    if not variantes:
        return code
    fallback = variantes[0]
    if locale is None:
        return fallback
    iso2 = (_countries_iso2_cache or {}).get(code)
    if iso2 is None:
        return fallback
    # "pt" sozinho é, para a CLDR, português do Brasil ("Polônia", "Vietnã"), e
    # o modelo escreve português europeu: a mesma resposta trazia as duas
    # grafias (ADR 334). Um "pt-BR" explícito continua a dar o do Brasil.
    normalizado = locale.replace("-", "_")
    if normalizado.lower() == "pt":
        normalizado = "pt_PT"
    try:
        parsed_locale = Locale.parse(normalizado)
    except (UnknownLocaleError, ValueError):
        return fallback
    return parsed_locale.territories.get(iso2, fallback)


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


def _best_variant_score(
    query: str, query_lower: str, variants: list[str], *, use_significant_word_logic: bool
) -> float:
    if use_significant_word_logic and any(
        _has_substring_match(query_lower, variant) for variant in variants
    ):
        return 1.0
    if not use_significant_word_logic:
        return max(fuzz.partial_ratio(query, variant) / 100.0 for variant in variants)
    score = max(_partial_score_at_a_word(query, variant) for variant in variants)
    if _missing_topic_word(query_lower, variants):
        return min(score, _MISSING_TOPIC_WORD_SCORE_CAP)
    return score


# partial_ratio aligns the query ANYWHERE inside the name, including from the
# middle of a word. Seen live (2026-12-09): "Air quality" aligned with "ater
# quality" inside "...ambient water quality" at 0.90, above the 0.85
# auto-accept, so the fuzzy stage answered with certainty and the semantic stage
# (PM2.5, 0.465) never ran. An alignment that starts inside a word is a
# character coincidence, not a match: capped below auto-accept, so it can still
# rank but never decides alone. Indicators only; countries keep plain
# partial_ratio (ADR 61).
_MID_WORD_SCORE_CAP = 0.6  # provisional, same cap as a missing topic word


def _partial_score_at_a_word(query: str, name: str) -> float:
    alignment = fuzz.partial_ratio_alignment(query, name)
    if alignment is None:
        return 0.0
    score = alignment.score / 100.0
    start = alignment.dest_start
    if 0 < start < len(name) and name[start - 1].isalnum() and name[start].isalnum():
        return min(score, _MID_WORD_SCORE_CAP)
    return score


def _sem_acentos(texto: str) -> str:
    """O texto sem diacríticos — "Égypte" e "Egypte" passam a ser a mesma
    cadeia para efeitos de comparação."""
    return "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )


def _rank(
    query: str,
    variants_by_code: dict[str, list[str]],
    *,
    exact_aliases: dict[str, tuple[str, str]],
    top_k: int,
    use_significant_word_logic: bool = True,
) -> list[ScoredMatch]:
    """`use_significant_word_logic=False` (countries, ADR 61 attempt 2)
    drops the substring-match/topic-word machinery — script-dependent,
    lexically PT/EN (see module docstring for the full reasoning) — and
    relies instead on a much wider confidence margin at the caller
    (tools_registry.py: COUNTRY_MARGIN_THRESHOLD=0.3, not the default 0.10)
    to catch near-ties like COD/COG that the removed machinery used to
    catch by accident (see ADR 61 for the Babel-variant asymmetry that
    caused the first attempt to regress)."""
    # SEM ACENTOS nos dois lados, e não só em maiúsculas. Observado ao vivo
    # (ADR 230): a pergunta dizia "Égypte", o modelo escreveu a menção sem o
    # acento, e a semelhança difusa comparou cadeias diferentes —
    #
    #     "Égypte"  ->  EGY 1.0, ARE 0.6   margem 0.4   resolve
    #     "Egypte"  ->  EGY 1.0, ARE 0.8   margem 0.2   PERGUNTA
    #
    # — pelo que o utilizador, que tinha nomeado o país por extenso, recebeu
    # Egito, Emirados Árabes Unidos e Reino Unido para escolher. Um acento a
    # menos não pode tornar um país ambíguo.
    #
    # Isto NÃO é a protecção por subcadeia que a ADR 61 retirou: não se procura
    # o nome dentro de outro, normaliza-se a mesma escrita dos dois lados antes
    # de comparar. O COD/COG do Congo não tem acentos e não muda — medido.
    normalized_query = _sem_acentos(query.strip()).upper()

    hit = exact_aliases.get(normalized_query)
    if hit is not None:
        code, name = hit
        return [ScoredMatch(code=code, name=name, score=1.0, method="exact")]

    query_lower = _sem_acentos(query).lower()
    scored = [
        ScoredMatch(
            code=code,
            name=variants[0],  # o nome MOSTRADO mantém os acentos
            score=_best_variant_score(
                _sem_acentos(query),
                query_lower,
                [_sem_acentos(v) for v in variants],
                use_significant_word_logic=use_significant_word_logic,
            ),
            method="fuzzy",
        )
        for code, variants in variants_by_code.items()
    ]
    scored.sort(key=lambda m: m.score, reverse=True)
    return scored[:top_k]


def country_names(codes: list[str]) -> dict[str, str]:
    """English name by ISO3 code, from the same cache as resolve_country —
    a direct lookup by already-known code, no query/matching involved."""
    _, variants_by_code = _load_countries()
    return {code: variants_by_code[code][0] for code in codes if code in variants_by_code}


@lru_cache(maxsize=1)
def _peer_groups_by_code() -> dict[str, tuple[str, str]]:
    raw: dict[str, dict[str, str]] = json.loads(COUNTRIES_PATH.read_text())
    return {
        code: (entry["region"], entry["income"])
        for code, entry in raw.items()
        if entry.get("region") and entry.get("income")
    }


def peer_groups(code: str) -> tuple[str, str] | None:
    """The World Bank region and income-group aggregate codes of a country, e.g.
    ("ECS", "HIC") for Portugal — both fetchable as country codes. None for an
    aggregate or an unknown code. From the World Bank's own classification in
    countries.json (ADR 454), not from regions.json's member lists."""
    return _peer_groups_by_code().get(code)


def iso3_codes() -> list[str]:
    """Every ISO3 code the World Bank publishes, from the same cache as
    resolve_country. The ingestion vocabulary validates chunk metadata
    against this — a mistyped code must not reach the index."""
    _, variants_by_code = _load_countries()
    return sorted(variants_by_code)


def _code_substring_matches(query: str, codes: dict[str, str]) -> list[ScoredMatch]:
    query_upper = query.upper()
    return [
        ScoredMatch(code=code, name=name, score=1.0, method="exact")
        for code, name in codes.items()
        if code.upper() in query_upper
    ]


async def resolve_indicator(query: str, *, top_k: int = 3) -> list[ScoredMatch]:
    """Resolves ONE indicator mention — the caller (tools_registry.py) is
    responsible for splitting a multi-entity question into one phrase per
    indicator before calling this, once per phrase."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        # SÓ os indicadores ESG. Os denominadores (população, PIB, área, força
        # de trabalho) vivem na mesma tabela e são dados de APOIO: resolvê-los
        # aqui poria "população total" como resposta a uma pergunta ESG.
        #
        # Medido ao ligar isto (ADR 177): sem o filtro, "poluição" devolvia
        # SP.POP.TOTL como terceiro candidato com 0.50 de pontuação difusa. Eu
        # tinha filtrado a camada SEMÂNTICA e esquecido esta — as duas leem
        # fontes diferentes, e a fronteira tem de existir nas duas.
        rows = (
            await session.scalars(select(IndicatorCatalog).where(IndicatorCatalog.role == "esg"))
        ).all()
    names = {row.indicator_code: row.name for row in rows}
    exact_aliases = {code.upper(): (code, name) for code, name in names.items()}
    exact_aliases.update({name.upper(): (code, name) for code, name in names.items()})

    code_hits = _code_substring_matches(query, names)
    if code_hits:
        return [code_hits[0]]

    variants_by_code = {code: [name] for code, name in names.items()}
    ranked = _rank(
        query, variants_by_code, exact_aliases=exact_aliases, top_k=len(variants_by_code)
    )
    return _without_the_subject_capped(query, ranked, names)[:top_k]


# Uma palavra que aparece em no máximo este número de nomes do catálogo nomeia o
# ASSUNTO de um indicador ("protected", "sanitation", "rural"); acima disso é
# vocabulário partilhado ("area", "total", "population"). Calibrado nas 482
# menções que o Contextualizador escreveu até 2026-12-01 (ADR 384): com 2, cinco
# resoluções mudam e as cinco ficam certas; com 3 ou 5 escapa a "protected area".
_SUBJECT_WORD_MAX_NAMES = 2


def _without_the_subject_capped(
    query: str, ranked: list[ScoredMatch], names: dict[str, str]
) -> list[ScoredMatch]:
    """Um candidato sem NENHUMA das palavras de assunto da menção não ganha
    por semelhança de caracteres, se outro candidato as tiver.

    O defeito (ADR 384, D7-02): "protected area (% of land area)" resolvia
    SOZINHO para "Forest area (% of land area)", 0.885 contra 0.774 — a unidade
    entre parênteses alinha quase inteira com o nome mais curto, e a margem
    passava os 0.10. A resposta citava a área florestal da Tailândia como área
    protegida, com estado `verified`.

    Sem lista curada: as palavras de assunto saem do próprio catálogo, pela
    raridade. E só corta quando outro candidato TEM a palavra — uma menção em
    português ("desemprego") não tem nenhuma no catálogo inglês e fica igual."""
    if not ranked or ranked[0].method == "exact":
        return ranked
    assunto = _palavras_de_assunto(query, names)
    if not assunto:
        return ranked

    def tem(m: ScoredMatch) -> bool:
        return _tem_palavra(m, assunto)

    if not any(tem(m) for m in ranked):
        return ranked
    cortados = [
        m if tem(m) else m._replace(score=min(m.score, _MISSING_TOPIC_WORD_SCORE_CAP))
        for m in ranked
    ]
    return sorted(cortados, key=lambda m: m.score, reverse=True)


def _palavras_de_assunto(query: str, names: dict[str, str]) -> set[str]:
    """As palavras da menção que nomeiam o ASSUNTO de um indicador: raras no
    catálogo (ADR 384)."""
    frequencia: dict[str, int] = {}
    for name in names.values():
        for palavra in _significant_words(_sem_acentos(name).lower()):
            frequencia[palavra] = frequencia.get(palavra, 0) + 1
    return {
        w
        for w in _significant_words(_sem_acentos(query).lower())
        if 0 < frequencia.get(w, 0) <= _SUBJECT_WORD_MAX_NAMES
    }


def _tem_palavra(m: ScoredMatch, palavras: set[str]) -> bool:
    return bool(palavras & set(_significant_words(_sem_acentos(m.name).lower())))


async def com_palavra_de_assunto(query: str, matches: list[ScoredMatch]) -> list[ScoredMatch]:
    """Os candidatos lexicais cujo NOME tem uma palavra de assunto da menção.

    Para quando o patamar semântico não clareia o piso (ADR 443). Uma palavra
    sozinha dá um embedding fraco: "temperature" pontua 0.385 contra a Land
    Surface Temperature, abaixo dos 0.40, enquanto "surface temperature" dá
    0.724. E o lexical empatava-a a 0.6 com "expenditure", que partilha as
    letras. A palavra rara no catálogo, escrita por extenso no nome, é a prova
    que os dois números não dão. O `"(none)"` da ADR 241 não tem nenhuma."""
    if not matches:
        return []
    session_factory = get_session_factory()
    async with session_factory() as session:
        rows = (
            await session.scalars(select(IndicatorCatalog).where(IndicatorCatalog.role == "esg"))
        ).all()
    return filtrar_por_assunto(query, matches, {row.indicator_code: row.name for row in rows})


def filtrar_por_assunto(
    query: str, matches: list[ScoredMatch], names: dict[str, str]
) -> list[ScoredMatch]:
    """A parte pura de `com_palavra_de_assunto`: os candidatos com TODAS as
    palavras de assunto da menção. "average age to have children" tem duas, e
    cada candidato lexical só tinha uma ("Prosperity gap (average shortfall…)",
    "Children in employment") — dois indicadores que não são o pedido."""
    assunto = _palavras_de_assunto(query, names)
    if not assunto:
        return []
    return [
        m
        for m in matches
        if m.method != "exact" and assunto <= set(_significant_words(_sem_acentos(m.name).lower()))
    ]


def resolve_country(query: str, *, top_k: int = 3) -> list[ScoredMatch]:
    """Resolves ONE country mention — see resolve_indicator's docstring.
    See _rank's docstring for use_significant_word_logic=False."""
    exact_aliases, variants_by_code = _load_countries()
    return _rank(
        query,
        variants_by_code,
        exact_aliases=exact_aliases,
        top_k=top_k,
        use_significant_word_logic=False,
    )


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


async def names_for(codes: list[str]) -> dict[str, str]:
    """Catalog names for indicator codes.

    The name is where the UNIT lives — the World Bank writes it into the
    name by convention ("... (micrograms per cubic meter)", "Unemployment,
    total (% of total labor force)"). Nothing else in the pipeline carries
    a unit, so this is what lets a fetch result state its own."""
    if not codes:
        return {}
    session_factory = get_session_factory()
    async with session_factory() as session:
        rows = (
            await session.scalars(
                select(IndicatorCatalog).where(IndicatorCatalog.indicator_code.in_(codes))
            )
        ).all()
    return {row.indicator_code: row.name for row in rows}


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

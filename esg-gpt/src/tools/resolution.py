"""Camada exact/fuzzy da cascata híbrida de resolução. Fase 2.5
(IMPLEMENTATION_PLAN.md), proposta §5.16.

Dois recursos resolvidos aqui, mesma lógica: exact (código OU nome batem
certo, case-insensitive) → fuzzy (rapidfuzz sobre o nome) → thresholds
provisórios (score>=0.85, margem>=0.10, §6.9). Indicador tem um terceiro
nível (semântico, Qdrant — src/agents/query_planning.py) para linguagem
vaga/cross-lingual; país fica só exact/fuzzy (a proposta só prevê a
coleção Qdrant `indicator_metadata`, nenhuma para países — casos como
"Congo" ambíguo entre RDC e República do Congo vão a clarificação, não a
um terceiro nível — verificado ao vivo: COD/COG empatam a 0.9, margem 0).

Verificado ao vivo dois casos que o exact-só-por-código deixava escapar:
"Portugal" (nome exato, não código) só resolvia por coincidência do fuzzy
dar 1.0; "PT" (ISO2) falhava — scripts/countries.json só tem ISO3. Por
isso o exact match aqui cobre nome E código, e países ganham ISO2 como
alias adicional (World Bank devolve os dois — skill worldbank-api).

País é um ficheiro estático (scripts/countries.json, scripts/
fetch_countries.py) carregado uma vez por processo — ao contrário de
indicator_catalog, não tem cadência de mudança que justifique ir a
Postgres a cada chamada.

Scorer é partial_ratio (melhor substring contígua), não WRatio nem
token_set_ratio — as três tentadas ao vivo, nesta ordem, cada uma a
resolver um problema e a criar outro:
- WRatio: falso positivo — uma frase inteira sobre CO2 pontuava 85.5
  contra um indicador completamente não relacionado (stress hídrico);
  satura quando os dois textos têm comprimentos muito diferentes
  (frase completa do utilizador vs. nome curto do indicador).
- token_set_ratio: corrige o caso acima, mas parte o caso "Congo" (RDC vs
  República do Congo) — "Congo, Dem. Rep." tem mais palavras extra que
  "Congo, Rep.", o que penaliza mais o candidato certo e nenhum dos dois
  sobrevive ao top-3.
- partial_ratio: sem falso positivo na frase de CO2 (indicador certo
  pontua acima do errado, nenhum perto do threshold) E dá score igual
  (100) às duas variantes de Congo quando a query é só "Congo".

Mas partial_ratio TEM o seu próprio problema, verificado ao vivo com a
frase completa "Qual é o valor para o Congo?" (não só a palavra
"Congo"): nomes de país muito curtos ("Togo", 4 caracteres) encontram
janelas de alinhamento por coincidência de caracteres em qualquer sítio
de uma frase longa e não relacionada, pontuando MAIS alto (0.75) do que
o candidato certo "Congo, Rep." (0.588) — "Congo, Dem. Rep." nem
aparecia no top-3. É o mesmo problema de assimetria de comprimento do
WRatio, só que ao contrário (favorece candidatos curtos, não frases
longas). Por isso há uma camada extra ANTES do fuzzy: se as palavras
significativas (>=4 letras) de uma variante do nome do candidato
aparecem todas como substring de fronteira de palavra na query
(case-insensitive), esse candidato ganha score 1.0 automaticamente.

Verificado ao vivo com um teste manual de 40 perguntas variadas (PT/EN,
países diferentes, com/sem erros — ver docs/decisions.md ADR 9/10): dois
problemas adicionais, ambos corrigidos aqui:
1. Nomes de país em português sem semelhança com o inglês ("Itália",
   "Alemanha", "Japão") não resolviam de forma nenhuma — nem por
   substring nem por fuzzy contra o nome EN, que é ruído quase aleatório
   entre strings tão diferentes. Cada país passa a ter uma LISTA de
   variantes de nome (EN + PT via babel.Locale("pt").territories,
   scripts/fetch_countries.py) — substring/fuzzy tomam o melhor score
   entre todas as variantes, não só a inglesa.
2. Um código exato (ex. "SP.DYN.LE00.IN") só resolvia via exact quando
   era a QUERY INTEIRA — assim que aparecia dentro de uma frase mais
   longa, caía para fuzzy e falhava. Códigos de indicador têm um formato
   muito distintivo (maiúsculas com pontos) improvável de aparecer por
   coincidência em texto livre, ao contrário de códigos de país de 3
   letras (esses sim colidem com palavras comuns) — por isso só
   indicadores ganham deteção de código como substring literal, não
   países.

ADR 12 (docs/decisions.md) — suporte a MÚLTIPLAS entidades por pergunta
(ex.: "compara o Brasil e a Índia"): as funções `resolve_*_mentions`
agrupam os hits literais (substring) por PALAVRAS PARTILHADAS — dois
candidatos que batem certo pela MESMA palavra competem pela mesma menção
(ex.: "Congo" -> COD e COG, ambíguo, pergunta ao utilizador); candidatos
que batem certo por palavras DISJUNTAS são menções distintas explícitas
(ex.: "Brasil" -> BRA, "Índia" -> IND, ambos resolvidos, sem pergunta
nenhuma). As funções `resolve_indicator`/`resolve_country` originais
ficam inalteradas (uma menção implícita só) — usadas onde só interessa
"qual é o melhor candidato", não deteção de múltiplas entidades.
"""

import json
import re
from pathlib import Path
from typing import Literal, NamedTuple

from rapidfuzz import fuzz
from sqlalchemy import select

from src.api.db import get_session_factory
from src.models.db import IndicatorCatalog

COUNTRIES_PATH = Path(__file__).resolve().parent.parent.parent / "scripts" / "countries.json"

SCORE_THRESHOLD = 0.85
MARGIN_THRESHOLD = 0.10

_countries_cache: dict[str, tuple[str, str]] | None = None  # alias -> (code, display_name)
_countries_variants_cache: dict[str, list[str]] | None = None  # code -> [name, name_pt]


class ScoredMatch(NamedTuple):
    code: str
    name: str
    score: float
    method: Literal["exact", "fuzzy", "semantic"]


# ADR 19/21 (docs/decisions.md): palavras isoladas que não batem
# literalmente com "name"/"name_pt" por serem uma forma gramatical
# diferente (adjetivo vs. substantivo — "mundial" vs. "Mundo") — não
# vale a pena um modelo de múltiplos aliases por país só por causa de 1
# caso conhecido; patch direto aqui em vez disso.
_EXTRA_ALIASES: dict[str, list[str]] = {"WLD": ["mundial"]}


def _load_countries() -> tuple[dict[str, tuple[str, str]], dict[str, list[str]]]:
    global _countries_cache, _countries_variants_cache
    if _countries_cache is None:
        raw: dict[str, dict[str, str]] = json.loads(COUNTRIES_PATH.read_text())
        aliases: dict[str, tuple[str, str]] = {}
        variants: dict[str, list[str]] = {}
        for code, entry in raw.items():
            name, name_pt = entry["name"], entry["name_pt"]
            aliases[code.upper()] = (code, name)
            aliases[entry["iso2"].upper()] = (code, name)
            aliases[name.upper()] = (code, name)
            aliases[name_pt.upper()] = (code, name)
            variants[code] = [name] if name_pt == name else [name, name_pt]
            for extra in _EXTRA_ALIASES.get(code, []):
                aliases[extra.upper()] = (code, name)
                variants[code].append(extra)
        _countries_cache = aliases
        _countries_variants_cache = variants
    return _countries_cache, _countries_variants_cache


# ADR 13/21 (docs/decisions.md): "sul" (3 letras) ficava fora do filtro
# de >=4 letras, "norte" (5 letras) já não — assimetria incidental do
# comprimento da palavra, não desenho: "África"/"Coreia" sozinhas
# resolviam confiantes para África do Sul/Coreia do Sul (só exigiam a
# palavra principal), mas nunca para as variantes "do Norte" (essas já
# exigiam as duas palavras). Caso especial, não é baixar o threshold
# geral para 3 — o ADR 13 já mostrou que isso reabre colisões piores
# (Sul aparece em Sudão do Sul/Coreia do Sul/África do Sul).
# ADR 26 (docs/decisions.md): "gdp" (3 letras) tinha o mesmo problema
# para NY.GDP.MKTP.KD.ZG ("GDP growth (annual %)") — "What was the GDP
# growth in Brazil?" não batia literal por faltar "gdp" ao conjunto de
# palavras exigidas. Sem risco de colisão (nenhum outro indicador do
# catálogo usa "gdp" no nome atualmente).
# ADR 34 (docs/decisions.md): "ppp" (3 letras) tinha o mesmo problema,
# mas desta vez CAUSAVA COLISÃO REAL, não só falha de match — sem "ppp"
# nos significant_words, EN.GHG.CO2.RT.GDP.PP.KD ("...per 2021 PPP $")
# ficava com um subconjunto ESTRITO das palavras de EN.GHG.CO2.RT.GDP.KD
# ("...per constant 2021 US$ of GDP") — qualquer query que batesse a 1ª
# batia sempre também a 2ª (score 1.0 empatado, nunca resolvia sozinha).
# Confirmado ao vivo que os 3 indicadores já existentes com "PPP" no
# nome (EG.EGY.PRIM.PP.KD, SI.POV.DDAY, SI.POV.UMIC) já se distinguem
# por outras palavras — adicionar "ppp" só os torna mais exigentes
# (nunca menos), sem risco de colisão nova.
_ALWAYS_SIGNIFICANT = {"sul", "gdp", "ppp"}

# ADR 43 (docs/decisions.md): partial_ratio como fallback de _best_variant_score
# não tem NENHUM filtro de palavras significativas, só alinhamento de
# carateres — "per capita" (substring longa e partilhada por dezenas de
# nomes de indicador) domina o alinhamento e ignora por completo a palavra
# que distingue o TÓPICO ("GDP"). Confirmado ao vivo:
# resolve_indicator("GDP per capita") devolvia "Energy use (kg of oil
# equivalent per capita)" a 0.846 — perto do limiar de auto-aceitação
# (0.85) sem "gdp" aparecer em lado nenhum do candidato.
_MISSING_TOPIC_WORD_SCORE_CAP = 0.6  # provisório, por calibrar


def _significant_words(name: str) -> list[str]:
    """Palavras >=4 letras — ignora "de"/"of"/"rep" etc. que dariam falsos
    positivos por serem demasiado curtas/comuns. Exceção: _ALWAYS_SIGNIFICANT."""
    return [
        w for w in re.findall(r"[a-zà-ÿ]+", name.lower()) if len(w) >= 4 or w in _ALWAYS_SIGNIFICANT
    ]


def _has_substring_match(query_lower: str, name: str) -> bool:
    words = _significant_words(name)
    if not words:
        return False
    return all(re.search(rf"\b{re.escape(w)}\b", query_lower) for w in words)


def _missing_topic_word(query_lower: str, variants: list[str]) -> bool:
    """ADR 43 — alguma palavra de _ALWAYS_SIGNIFICANT presente na query está
    ausente de TODAS as variantes do candidato (nem sequer é mencionada).

    Restrito a _ALWAYS_SIGNIFICANT, não a _significant_words(query) inteiro
    — verificado ao vivo que a versão geral capava candidatos CORRETOS em
    frases completas/code-switched (ex. "tendência de crescimento do GDP"
    contra o candidato real "GDP growth (annual %)": a query nunca contém a
    palavra inglesa "growth", nem "what"/"portugal"/"desde" aparecem em
    NENHUM nome de indicador — um filtro por qualquer palavra >=4 letras
    capava a esmagadora maioria dos candidatos, certos e errados, só por
    a query ser uma frase real em vez de um termo isolado). _ALWAYS_
    SIGNIFICANT é curada precisamente para ser âncora de tópico, não uma
    palavra de frase qualquer — por isso é o único conjunto seguro aqui."""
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
    """Nome (EN) por código ISO3 — reaproveita o cache já carregado por
    _load_countries() (resolve_country/resolve_country_mentions). ADR
    36 (docs/decisions.md): usado para nomear os membros de um grupo em
    RegionMembershipBundle, não para resolução de menções — nenhuma
    query envolvida, só um lookup direto por código já conhecido."""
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
    """code -> conjunto de palavras significativas que bateram certo (da
    primeira variante do nome que bater certo por inteiro)."""
    hits: dict[str, set[str]] = {}
    for code, variants in variants_by_code.items():
        for variant in variants:
            words = set(_significant_words(variant))
            if words and all(re.search(rf"\b{re.escape(w)}\b", query_lower) for w in words):
                hits[code] = words
                break
    return hits


def _cluster_by_shared_words(hits: dict[str, set[str]]) -> list[list[str]]:
    """Union-find: códigos que partilham >=1 palavra ficam no mesmo grupo
    (competem pela mesma menção, ex. Congo); grupos disjuntos = menções
    distintas explícitas na query (ex. Brasil e Índia)."""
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
    """Deteta uma ou mais MENÇÕES distintas na query (ADR 12). Sem hits
    literais, devolve uma única menção implícita via fuzzy (comportamento
    de _rank, inalterado). Grupo de 1 candidato = menção resolvida
    explicitamente (method="exact", sem ambiguidade); grupo de >1 =
    ambiguidade genuína dentro dessa menção (method="fuzzy", score 1.0
    empatado — is_confident() já trata isto corretamente via margem).

    ADR 13 (docs/decisions.md): uma entidade escrita incorretamente ao
    lado de outra que bate certo literalmente não pode desaparecer
    silenciosamente — verificado ao vivo que "Brasil e Portgal" só
    devolvia o Brasil, o "Portgal" (typo de Portugal) ficava de fora sem
    qualquer sinal. Depois de resolver os hits literais, corre-se fuzzy
    normal sobre os candidatos AINDA não capturados; se o melhor sobrar
    do threshold/margem normais, entra como mais uma menção confiante."""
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
    """Como resolve_indicator, mas deteta múltiplas menções (ADR 12) —
    ex. dois códigos de indicador na mesma pergunta."""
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
    """Como resolve_country, mas deteta múltiplas menções (ADR 12) — ex.
    "compara o Brasil e a Índia" resolve os dois, sem clarificação."""
    exact_aliases, variants_by_code = _load_countries()
    return _detect_mentions(query, variants_by_code, exact_aliases=exact_aliases, top_k=top_k)


def _short_description(row: IndicatorCatalog) -> str | None:
    """1ª frase de long_definition (fallback source_note quando faltar —
    ambos vêm do ADR 30), capada a 200 chars por segurança. Corta na
    ÚLTIMA PALAVRA INTEIRA antes do limite (nunca a meio de uma palavra)
    — achado ao vivo: um corte cego em [:200] partia palavras a meio
    ("standardized to carbon dioxi..."). Termina em "..." quando cortada;
    só acrescenta "." quando a frase cabe inteira. Só para distinguir
    candidatos parecidos numa clarificação (ADR 32) — não substitui o
    documento sintético completo (ADR 27/31) para perguntas reais de
    metodologia."""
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
    """ADR 32 — usada só por query_planning._clarification_for, e só
    quando uma clarificação de indicador está mesmo a acontecer (não em
    toda resolução confiante) — 1 query pontual pelos poucos códigos já
    candidatos (top_k, tipicamente 3), independente de como cada um foi
    resolvido (exact/fuzzy/semantic) — ao contrário de enriquecer
    ScoredMatch dentro de resolve_indicator_mentions, que pagaria esta
    consulta em TODA chamada, mesmo quando a resolução é confiante e
    nenhuma clarificação chega a ser mostrada."""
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
    """§6.9 — thresholds provisórios: melhor match >=score_threshold E
    margem para o 2º >=margin_threshold. Um match "exact" (código ou nome
    bateram certo) é sempre confiante — não há concorrente por definição,
    a margem não se aplica. Lista vazia ou com 1 elemento só nunca é
    confiante além de exact (margem indefinida).

    score_threshold é configurável: verificado ao vivo que 0.85 (calibrado
    para similaridade de string) nunca é atingido por scores semânticos
    (similaridade cosseno) em queries vagas/cross-lingual — tipicamente
    0.3-0.78 mesmo quando o top resultado está claramente certo. Escala
    diferente, threshold diferente — query_planning.py usa um mais baixo
    para matches method="semantic"."""
    if not matches:
        return False
    if matches[0].method == "exact":
        return True
    if matches[0].score < score_threshold:
        return False
    if len(matches) == 1:
        return False
    return (matches[0].score - matches[1].score) >= margin_threshold

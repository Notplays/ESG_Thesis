"""Unit tests for src/tools/resolution.py (Fase 2.5, IMPLEMENTATION_PLAN.md).

Mocks get_session_factory for indicators (same pattern as
tests/unit/test_worldbank.py) and patches the countries cache directly for
country tests — no real Postgres/filesystem needed for this suite. Live
verification (real catalog, real countries.json, real edge cases like
"Congo" and "PT") already done manually against the dev stack.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.models.db import IndicatorCatalog
from src.tools import resolution
from src.tools.resolution import (
    ScoredMatch,
    country_names,
    is_confident,
    localized_country_name,
    resolve_country,
    resolve_indicator,
    short_descriptions_for,
)


class _FakeSessionCM:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *args):
        pass


class _FakeIndicatorRow:
    def __init__(self, indicator_code: str, name: str):
        self.indicator_code = indicator_code
        self.name = name


@pytest.fixture(autouse=True)
def _reset_countries_cache():
    resolution._countries_cache = None
    resolution._countries_variants_cache = None
    resolution._countries_iso2_cache = None
    yield
    resolution._countries_cache = None
    resolution._countries_variants_cache = None
    resolution._countries_iso2_cache = None


@pytest.fixture
def _fake_countries():
    return {
        "PRT": {"name": "Portugal", "iso2": "PT", "name_pt": "Portugal"},
        "COD": {"name": "Congo, Dem. Rep.", "iso2": "CD", "name_pt": "Congo - Kinshasa"},
        "COG": {"name": "Congo, Rep.", "iso2": "CG", "name_pt": "República do Congo"},
        "DEU": {"name": "Germany", "iso2": "DE", "name_pt": "Alemanha"},
        "ITA": {"name": "Italy", "iso2": "IT", "name_pt": "Itália"},
    }


def _patch_countries_file(tmp_path, data, monkeypatch):
    import json

    path = tmp_path / "countries.json"
    path.write_text(json.dumps(data))
    monkeypatch.setattr(resolution, "COUNTRIES_PATH", path)


@pytest.mark.asyncio
async def test_resolve_indicator_exact_code_match():
    rows = [_FakeIndicatorRow("SP.POP.TOTL", "Population, total")]
    session = MagicMock()
    session.scalars = AsyncMock(return_value=MagicMock(all=lambda: rows))

    with patch.object(
        resolution, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
    ):
        matches = await resolve_indicator("sp.pop.totl")

    assert matches == [
        ScoredMatch(code="SP.POP.TOTL", name="Population, total", score=1.0, method="exact")
    ]
    assert is_confident(matches) is True


@pytest.mark.asyncio
async def test_resolve_indicator_exact_name_match_case_insensitive():
    rows = [_FakeIndicatorRow("AG.LND.PFLS.HA", "Primary Forest Loss")]
    session = MagicMock()
    session.scalars = AsyncMock(return_value=MagicMock(all=lambda: rows))

    with patch.object(
        resolution, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
    ):
        matches = await resolve_indicator("primary forest loss")

    assert matches[0].method == "exact"
    assert matches[0].code == "AG.LND.PFLS.HA"


@pytest.mark.asyncio
async def test_resolve_indicator_exact_code_matches_even_embedded_in_a_sentence():
    """Regression: an exact code used to only match when it was the WHOLE
    query — embedded in a longer sentence it fell through to fuzzy and
    failed. Codes have a distinctive format (uppercase+dots), unlikely to
    appear by coincidence in free text — safe to detect as a literal
    substring."""
    rows = [_FakeIndicatorRow("SP.DYN.LE00.IN", "Life expectancy at birth, total (years)")]
    session = MagicMock()
    session.scalars = AsyncMock(return_value=MagicMock(all=lambda: rows))

    with patch.object(
        resolution, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
    ):
        matches = await resolve_indicator("Quero o indicador SP.DYN.LE00.IN para o Japão")

    assert matches == [
        ScoredMatch(
            code="SP.DYN.LE00.IN",
            name="Life expectancy at birth, total (years)",
            score=1.0,
            method="exact",
        )
    ]


@pytest.mark.asyncio
async def test_resolve_indicator_full_sentence_does_not_false_positive():
    """Regression: fuzz.WRatio saturated at 0.855 for a full sentence against
    an UNRELATED indicator (false positive above the 0.85 threshold) whenever
    the two texts had very different lengths — exactly this case (user
    sentence vs. short indicator name). partial_ratio fixes it."""
    rows = [
        _FakeIndicatorRow(
            "EN.CLC.HEAT.XD",
            "Level of water stress: freshwater withdrawal as a proportion of "
            "available freshwater resources",
        ),
    ]
    session = MagicMock()
    session.scalars = AsyncMock(return_value=MagicMock(all=lambda: rows))
    sentence = "Qual foi a emissão de CO2 per capita de Portugal em 2021?"

    with patch.object(
        resolution, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
    ):
        matches = await resolve_indicator(sentence)

    assert is_confident(matches) is False


# --- Penalize partial_ratio when a topic word is missing from the candidate ---


@pytest.mark.asyncio
async def test_resolve_indicator_gdp_per_capita_does_not_almost_auto_accept_unrelated_candidate():
    """Live-confirmed case: resolve_indicator("GDP per capita") returned
    "Energy use (kg of oil equivalent per capita)" at 0.846 — close to the
    auto-accept threshold (0.85) just because "per capita" dominated the
    partial_ratio alignment; "gdp" (the word that distinguishes the TOPIC)
    doesn't appear anywhere in the candidate. Without the catalog actually
    having "GDP per capita", the score should stay well below threshold,
    never close to auto-accepting an unrelated indicator."""
    rows = [
        _FakeIndicatorRow("EG.USE.PCAP.KG.OE", "Energy use (kg of oil equivalent per capita)"),
    ]
    session = MagicMock()
    session.scalars = AsyncMock(return_value=MagicMock(all=lambda: rows))

    with patch.object(
        resolution, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
    ):
        matches = await resolve_indicator("GDP per capita")

    assert matches[0].score <= resolution._MISSING_TOPIC_WORD_SCORE_CAP
    assert is_confident(matches) is False


@pytest.mark.asyncio
async def test_resolve_indicator_correct_gdp_candidate_is_not_penalized():
    """A palavra de tópico ("gdp") APARECE no candidato certo — o teto da
    Correção 1 nunca se aplica aqui, mesmo sem bater substring completo
    (falta "annual" na query)."""
    rows = [_FakeIndicatorRow("NY.GDP.MKTP.KD.ZG", "GDP growth (annual %)")]
    session = MagicMock()
    session.scalars = AsyncMock(return_value=MagicMock(all=lambda: rows))

    with patch.object(
        resolution, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
    ):
        matches = await resolve_indicator("What was the GDP growth in Brazil?")

    assert matches[0].score > resolution._MISSING_TOPIC_WORD_SCORE_CAP


@pytest.mark.asyncio
async def test_resolve_indicator_code_switched_sentence_is_not_penalized_by_generic_words():
    """Regressão evitada deliberadamente: a versão mais ampla da Correção 1
    (penalizar por QUALQUER _significant_words da query, não só
    _ALWAYS_SIGNIFICANT) capava candidatos corretos em frases completas —
    "what"/"portugal"/"desde" nunca aparecem em nome nenhum de indicador,
    o que capava a esmagadora maioria dos candidatos só por serem uma
    frase real em vez de um termo isolado. Restrito a _ALWAYS_SIGNIFICANT
    evita este falso positivo: nenhuma dessas palavras está na query, logo
    o teto nunca se aplica aqui (o score já é naturalmente baixo por
    partial_ratio sozinho, não pela penalização)."""
    rows = [_FakeIndicatorRow("NY.GDP.MKTP.KD.ZG", "GDP growth (annual %)")]
    session = MagicMock()
    session.scalars = AsyncMock(return_value=MagicMock(all=lambda: rows))
    sentence = "What is the tendência de crescimento do GDP in Portugal desde 2000?"

    with patch.object(
        resolution, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
    ):
        await resolve_indicator(sentence)

    assert resolution._missing_topic_word(sentence.lower(), ["GDP growth (annual %)"]) is False


@pytest.mark.asyncio
async def test_resolve_indicator_ambiguous_fuzzy_tie_not_confident():
    rows = [
        _FakeIndicatorRow("A.1", "Renewable electricity output (% of total electricity output)"),
        _FakeIndicatorRow(
            "A.2", "Renewable energy consumption (% of total final energy consumption)"
        ),
    ]
    session = MagicMock()
    session.scalars = AsyncMock(return_value=MagicMock(all=lambda: rows))

    with patch.object(
        resolution, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
    ):
        matches = await resolve_indicator("population total")

    assert is_confident(matches) is False


def test_resolve_country_exact_code_match(tmp_path, monkeypatch, _fake_countries):
    _patch_countries_file(tmp_path, _fake_countries, monkeypatch)

    matches = resolve_country("PRT")

    assert matches == [ScoredMatch(code="PRT", name="Portugal", score=1.0, method="exact")]
    assert is_confident(matches) is True


def test_country_names_returns_name_for_known_codes(tmp_path, monkeypatch, _fake_countries):
    """Used by RegionMembershipBundle to name a group's members, without
    going through the resolution cascade (direct lookup by known code, not
    a free-text query)."""
    _patch_countries_file(tmp_path, _fake_countries, monkeypatch)

    result = country_names(["PRT", "DEU"])

    assert result == {"PRT": "Portugal", "DEU": "Germany"}


def test_country_names_skips_unknown_codes(tmp_path, monkeypatch, _fake_countries):
    _patch_countries_file(tmp_path, _fake_countries, monkeypatch)

    result = country_names(["PRT", "ZZZ"])

    assert result == {"PRT": "Portugal"}


def test_resolve_country_exact_iso2_alias_match(tmp_path, monkeypatch, _fake_countries):
    _patch_countries_file(tmp_path, _fake_countries, monkeypatch)

    matches = resolve_country("pt")

    assert matches[0] == ScoredMatch(code="PRT", name="Portugal", score=1.0, method="exact")


def test_resolve_country_exact_name_match(tmp_path, monkeypatch, _fake_countries):
    _patch_countries_file(tmp_path, _fake_countries, monkeypatch)

    matches = resolve_country("portugal")

    assert matches[0] == ScoredMatch(code="PRT", name="Portugal", score=1.0, method="exact")


def test_resolve_country_genuine_ambiguity_not_confident(tmp_path, monkeypatch, _fake_countries):
    _patch_countries_file(tmp_path, _fake_countries, monkeypatch)

    matches = resolve_country("Congo")

    assert {m.code for m in matches[:2]} == {"COD", "COG"}
    assert is_confident(matches) is False


def test_resolve_country_ambiguity_survives_full_sentence(tmp_path, monkeypatch, _fake_countries):
    """Regressão (ADR 61 attempt 2): sem a proteção por substring (removida
    para países), "Congo, Rep." (COG) pontua 1.0 contra esta frase e
    "Congo, Dem. Rep." (COD) só 0.8 — COG herdou do Babel/CLDR espanhol
    uma variante "Congo" (com C) que COD não tem (só "Kongo", com K).
    Margem 0.2, insuficiente para a margem por omissão (0.10) mas
    corretamente insuficiente para a margem real usada em produção para
    países (tools_registry.COUNTRY_MARGIN_THRESHOLD=0.3) — ver o teste
    seguinte para o porquê de 0.10 já não bastar sozinho."""
    countries = dict(_fake_countries)
    countries["TGO"] = {"name": "Togo", "iso2": "TG", "name_pt": "Togo"}
    _patch_countries_file(tmp_path, countries, monkeypatch)

    matches = resolve_country("Qual é o valor para o Congo?")

    assert {m.code for m in matches[:2]} == {"COD", "COG"}
    assert is_confident(matches, margin_threshold=0.3) is False


def test_resolve_country_ambiguity_needs_wider_margin_than_default(
    tmp_path, monkeypatch, _fake_countries
):
    """Documenta explicitamente porque tools_registry.py usa uma margem
    mais larga (0.3) para países em vez do default do módulo (0.10): à
    margem por omissão, este cenário conta (incorretamente) como
    confiante."""
    countries = dict(_fake_countries)
    countries["TGO"] = {"name": "Togo", "iso2": "TG", "name_pt": "Togo"}
    _patch_countries_file(tmp_path, countries, monkeypatch)

    matches = resolve_country("Qual é o valor para o Congo?")

    assert is_confident(matches) is True  # margem por omissão: errado, não devia ser confiante


def test_resolve_country_unique_substring_in_full_sentence_is_confident(
    tmp_path, monkeypatch, _fake_countries
):
    _patch_countries_file(tmp_path, _fake_countries, monkeypatch)

    matches = resolve_country("Qual foi a emissão de CO2 per capita de Portugal em 2021?")

    assert matches[0] == ScoredMatch(code="PRT", name="Portugal", score=1.0, method="fuzzy")
    assert is_confident(matches) is True


def test_resolve_country_resolves_via_pt_name_when_unrelated_to_english_name(
    tmp_path, monkeypatch, _fake_countries
):
    """Regression: Portuguese country names with no similarity to the
    English name ("Itália", "Alemanha") did not resolve at all — not even
    "Germany" showed up in the top-5 against "na Alemanha". Each country now
    has a list of name variants (EN + PT); the best score across variants
    resolves."""
    _patch_countries_file(tmp_path, _fake_countries, monkeypatch)

    matches = resolve_country("Quantos hospitais existem na Alemanha?")

    assert matches[0] == ScoredMatch(code="DEU", name="Germany", score=1.0, method="fuzzy")
    assert is_confident(matches) is True


def test_resolve_country_resolves_via_babel_localized_name(tmp_path, monkeypatch, _fake_countries):
    """ADR 58: countries get a fuzzy variant per catalog-supported locale
    from Babel's CLDR data, not just EN+PT — "Deutschland" (native German
    name, present nowhere in the EN/PT variant list) should now resolve."""
    _patch_countries_file(tmp_path, _fake_countries, monkeypatch)

    matches = resolve_country("Wie viele Krankenhäuser gibt es in Deutschland?")

    assert matches[0] == ScoredMatch(code="DEU", name="Germany", score=1.0, method="fuzzy")


def test_resolve_country_babel_variant_never_becomes_an_exact_alias(
    tmp_path, monkeypatch, _fake_countries
):
    """Regression guard: a Babel-sourced name must only ever compete as a
    fuzzy variant, never get registered as an exact alias — an exact alias
    short-circuits _rank() and would silently break genuine ambiguity (the
    Spanish CLDR entry for "Congo" with no qualifier, which maps to COG
    only, was caught doing exactly this during implementation)."""
    _patch_countries_file(tmp_path, _fake_countries, monkeypatch)

    matches = resolve_country("Congo")

    assert {m.code for m in matches[:2]} == {"COD", "COG"}
    assert is_confident(matches) is False


def test_localized_country_name_returns_the_translation_for_a_locale(
    tmp_path, monkeypatch, _fake_countries
):
    _patch_countries_file(tmp_path, _fake_countries, monkeypatch)
    assert localized_country_name("DEU", "fr") == "Allemagne"


def test_localized_country_name_bare_pt_is_european_portuguese(tmp_path, monkeypatch):
    """ADR 334: "pt" sozinho dava "Polônia" (CLDR = Brasil) ao lado do
    "Polónia" que o modelo escreve. "pt-BR" explícito continua brasileiro."""
    paises = {"POL": {"name": "Poland", "iso2": "PL", "name_pt": "Polónia"}}
    _patch_countries_file(tmp_path, paises, monkeypatch)
    assert localized_country_name("POL", "pt") == "Polónia"
    assert localized_country_name("POL", "pt-PT") == "Polónia"
    assert localized_country_name("POL", "pt-BR") == "Polônia"


def test_localized_country_name_falls_back_to_english_when_locale_is_none(
    tmp_path, monkeypatch, _fake_countries
):
    _patch_countries_file(tmp_path, _fake_countries, monkeypatch)
    assert localized_country_name("DEU", None) == "Germany"


def test_localized_country_name_falls_back_to_english_for_unrecognized_locale(
    tmp_path, monkeypatch, _fake_countries
):
    """An unrecognized locale code (Babel raises UnknownLocaleError) falls
    back to the English canonical name rather than raising — never crash
    the graph over a display label."""
    _patch_countries_file(tmp_path, _fake_countries, monkeypatch)
    assert localized_country_name("DEU", "xx") == "Germany"


def test_is_confident_empty_list():
    assert is_confident([]) is False


def test_is_confident_single_low_score_fuzzy_match():
    assert is_confident([ScoredMatch(code="X", name="x", score=0.5, method="fuzzy")]) is False


def test_is_confident_single_high_score_fuzzy_match_no_margin():
    # só um candidato, sem 2º para comparar margem -> não confiante
    assert is_confident([ScoredMatch(code="X", name="x", score=0.95, method="fuzzy")]) is False


def test_is_confident_clear_winner():
    matches = [
        ScoredMatch(code="X", name="x", score=0.95, method="fuzzy"),
        ScoredMatch(code="Y", name="y", score=0.5, method="fuzzy"),
    ]
    assert is_confident(matches) is True


async def _resolve_against(names: dict[str, str], query: str):
    rows = [_FakeIndicatorRow(code, name) for code, name in names.items()]
    session = MagicMock()
    session.scalars = AsyncMock(return_value=MagicMock(all=lambda: rows))
    with patch.object(
        resolution, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
    ):
        return await resolve_indicator(query)


_AREAS = {
    "AG.LND.FRST.ZS": "Forest area (% of land area)",
    "ER.PTD.TOTL.ZS": "Terrestrial and marine protected areas (% of total territorial area)",
    "AG.LND.AGRI.ZS": "Agricultural land (% of land area)",
    "AG.LND.TOTL.K2": "Land area (sq. km)",
    "EN.LND.LTMP.DC": "Land Surface Temperature",
}


@pytest.mark.asyncio
async def test_the_unit_in_brackets_does_not_beat_the_subject():
    """D7-02 (ADR 384): "protected area (% of land area)" resolvia SOZINHO para
    a área florestal, 0.885 contra 0.774, e a resposta citava a floresta da
    Tailândia como área protegida com estado `verified`."""
    matches = await _resolve_against(_AREAS, "protected area (% of land area)")
    assert matches[0].code == "ER.PTD.TOTL.ZS"
    assert not (matches[0].code == "AG.LND.FRST.ZS" and is_confident(matches))


@pytest.mark.asyncio
async def test_a_mention_without_catalog_words_is_unchanged():
    """Uma menção em português não tem palavras do catálogo inglês: a regra não
    corta ninguém, e a resolução é a de antes."""
    sem_regra = resolution._rank(
        "área florestal",
        {c: [n] for c, n in _AREAS.items()},
        exact_aliases={},
        top_k=3,
    )
    com_regra = await _resolve_against(_AREAS, "área florestal")
    assert [m.code for m in com_regra] == [m.code for m in sem_regra]


@pytest.mark.asyncio
async def test_a_shared_word_is_not_a_subject_word():
    """ "area" está em vários nomes: não distingue, e não corta a floresta numa
    pergunta sobre floresta."""
    matches = await _resolve_against(_AREAS, "forest area (% of land area)")
    assert matches[0].code == "AG.LND.FRST.ZS"
    assert is_confident(matches)


# --- Short description to disambiguate similarly-named indicators ---


def _catalog_row(**overrides) -> IndicatorCatalog:
    defaults = {
        "indicator_code": "EN.ATM.CO2E.PC",
        "name": "CO2 emissions",
        "long_definition": None,
        "source_note": None,
    }
    defaults.update(overrides)
    return IndicatorCatalog(**defaults)


def test_short_description_uses_first_sentence_of_long_definition():
    row = _catalog_row(long_definition="First sentence. Second sentence with more detail.")

    assert resolution._short_description(row) == "First sentence."


def test_short_description_falls_back_to_source_note():
    row = _catalog_row(long_definition=None, source_note="From source note. Rest ignored.")

    assert resolution._short_description(row) == "From source note."


def test_short_description_returns_none_when_both_fields_missing():
    row = _catalog_row(long_definition=None, source_note=None)

    assert resolution._short_description(row) is None


def test_short_description_truncates_at_word_boundary_not_mid_word():
    """Live-found bug: a blind [:200] slice split words mid-word
    ("standardized to carbon dioxi..."). Must never cut mid-word."""
    long_text = (
        "Total annual emissions of carbon dioxide (CO2), one of the six Kyoto "
        "greenhouse gases (GHG), from the agriculture, energy, waste, and "
        "industrial sectors, excluding LULUCF, standardized to carbon dioxide "
        "equivalent using GWP values for consistent reporting across gases."
    )
    row = _catalog_row(long_definition=long_text)

    description = resolution._short_description(row)

    assert description is not None
    assert description.endswith("...")
    core = description.removesuffix("...")
    assert len(core) < 200  # cortou antes do limite bruto
    assert long_text.startswith(core)  # prefixo real do texto original
    assert long_text[len(core)] == " "  # parou exatamente numa fronteira de palavra


@pytest.mark.asyncio
async def test_short_descriptions_for_queries_only_requested_codes():
    rows = [_catalog_row(indicator_code="A", long_definition="Definition A.")]
    session = MagicMock()
    session.scalars = AsyncMock(return_value=MagicMock(all=lambda: rows))

    with patch.object(
        resolution, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
    ):
        result = await short_descriptions_for(["A"])

    assert result == {"A": "Definition A."}


@pytest.mark.asyncio
async def test_short_descriptions_for_empty_codes_skips_query():
    with patch.object(resolution, "get_session_factory") as mock_factory:
        result = await short_descriptions_for([])

    mock_factory.assert_not_called()
    assert result == {}


@pytest.mark.asyncio
async def test_a_denominator_is_never_a_resolution_candidate():
    """Medido ao ligar os denominadores (ADR 177): sem o filtro por papel,
    "poluição" devolvia SP.POP.TOTL como terceiro candidato com 0.50. Eu tinha
    filtrado a camada SEMÂNTICA e esquecido a difusa — as duas leem fontes
    diferentes, e a fronteira tem de existir nas duas."""
    rows = [_FakeIndicatorRow("EN.ATM.PM25.MC.M3", "PM2.5 air pollution, mean annual exposure")]
    session = MagicMock()
    # A consulta filtrada devolve só o ESG; é isso que este teste fixa, e a
    # asserção sobre o SQL garante que o filtro existe mesmo.
    session.scalars = AsyncMock(return_value=MagicMock(all=lambda: rows))

    with patch.object(
        resolution, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
    ):
        matches = await resolution.resolve_indicator("poluição", top_k=3)

    assert [m.code for m in matches] == ["EN.ATM.PM25.MC.M3"]
    assert "role" in str(session.scalars.await_args.args[0])


def test_an_unknown_code_returns_itself_instead_of_raising():
    """O docstring promete que um rótulo de apresentação nunca levanta, e
    levantava. Apanhado ao vivo (ADR 179): o VERIFICADOR chamou isto com 'LAC',
    um agregado do Banco Mundial escrito pelo modelo, e o KeyError matou o
    turno."""
    assert resolution.localized_country_name("LAC", "pt") == "LAC"
    assert resolution.localized_country_name("LAC", None) == "LAC"
    # O caminho normal não muda.
    assert resolution.localized_country_name("BRA", None) == "Brazil"


@pytest.mark.parametrize(
    "nome,codigo",
    [
        ("Turkey", "TUR"),
        ("Swaziland", "SWZ"),
        ("Czech Republic", "CZE"),
        ("Ivory Coast", "CIV"),
        ("East Timor", "TLS"),
    ],
)
def test_the_common_english_name_of_a_renamed_country_resolves(nome, codigo):
    """ADR 386, HD-09: "Turkey" dava TUR 0.909 contra TKM 0.833 e o sistema
    perguntava se era o Turquemenistão."""
    resolution._countries_cache = None
    matches = resolution.resolve_country(nome)
    assert matches[0].code == codigo and matches[0].method == "exact"


# --- an alignment that starts inside a word decides nothing (2026-12-09) ---


def test_a_fuzzy_match_starting_mid_word_stays_below_auto_accept():
    """Live: "Air quality" aligned with "ater quality" inside "water quality"
    at 0.90 and resolved to the water indicator, so PM2.5 was never tried."""
    name = "Proportion of bodies of water with good ambient water quality"

    score = resolution._best_variant_score(
        "Air quality", "air quality", [name], use_significant_word_logic=True
    )

    assert score < 0.85


def test_a_fuzzy_match_at_a_word_start_keeps_its_score():
    name = "Proportion of bodies of water with good ambient water quality"

    score = resolution._best_variant_score(
        "water quality", "water quality", [name], use_significant_word_logic=True
    )

    assert score >= 0.85


def test_countries_keep_plain_partial_ratio():
    """ADR 61: the country path has no word logic, and this change leaves it so."""
    plain = resolution._best_variant_score(
        "ater", "ater", ["Water"], use_significant_word_logic=False
    )

    assert plain == 1.0


# --- palavra de assunto quando o semântico não clareia o piso (ADR 443) ------

_NOMES_443 = {
    "EN.LND.LTMP.DC": "Land Surface Temperature",
    "GB.XPD.RSDV.GD.ZS": "Research and development expenditure (% of GDP)",
    "SE.XPD.TOTL.GB.ZS": "Government expenditure on education, total (% of government expenditure)",
    "SI.SPR.PGAP": "Prosperity gap (average shortfall from a prosperity standard of $28/day)",
    "SL.TLF.0714.ZS": "Children in employment, total (% of children ages 7-14)",
    "EG.ELC.ACCS.ZS": "Access to electricity (% of population)",
}


def _m443(code: str, score: float = 0.6) -> resolution.ScoredMatch:
    return resolution.ScoredMatch(code=code, name=_NOMES_443[code], score=score, method="fuzzy")


def test_a_rare_catalogue_word_keeps_the_lexical_candidate_that_names_it():
    """Uso real: "temperature" empatava a 0.6 com "expenditure" e o semântico
    dava 0.385; a resposta dizia que não havia dados de temperatura."""
    empatados = [_m443("GB.XPD.RSDV.GD.ZS"), _m443("SE.XPD.TOTL.GB.ZS"), _m443("EN.LND.LTMP.DC")]
    ficam = resolution.filtrar_por_assunto("temperature", empatados, _NOMES_443)
    assert [m.code for m in ficam] == ["EN.LND.LTMP.DC"]


def test_every_subject_word_must_be_in_the_name():
    candidatos = [_m443("SI.SPR.PGAP"), _m443("SL.TLF.0714.ZS")]
    assert (
        resolution.filtrar_por_assunto("average age to have children", candidatos, _NOMES_443) == []
    )


def test_a_phrase_with_no_catalogue_word_keeps_nothing():
    """O `(none)` da ADR 241 continua sem candidatos."""
    assert (
        resolution.filtrar_por_assunto("(none)", [_m443("EG.ELC.ACCS.ZS", 0.667)], _NOMES_443) == []
    )

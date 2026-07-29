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
    resolve_country,
    resolve_country_mentions,
    resolve_indicator,
    resolve_indicator_mentions,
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
    yield
    resolution._countries_cache = None
    resolution._countries_variants_cache = None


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
    """Regressão: teste manual com 40 perguntas (ADR 9/10) mostrou que um
    código exato só resolvia via exact quando era a QUERY INTEIRA — assim
    que aparecia dentro de uma frase mais longa ("...o indicador
    SP.DYN.LE00.IN para o Japão"), caía para fuzzy e falhava feio. Códigos
    têm formato distintivo (maiúsculas+pontos), improvável por coincidência
    em texto livre — seguro detetar como substring literal."""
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
    """Regressão: verificado ao vivo que fuzz.WRatio saturava a 0.855 numa
    frase inteira contra um indicador NÃO relacionado (falso positivo
    acima do threshold 0.85) sempre que os dois textos tinham comprimentos
    muito diferentes — exatamente este caso (frase do utilizador vs. nome
    curto do indicador). partial_ratio corrige isto."""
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


# --- ADR 43, Correção 1: penalizar partial_ratio por palavra de tópico ausente ---


@pytest.mark.asyncio
async def test_resolve_indicator_gdp_per_capita_does_not_almost_auto_accept_unrelated_candidate():
    """Caso confirmado ao vivo (ADR 43): resolve_indicator("GDP per
    capita") devolvia "Energy use (kg of oil equivalent per capita)" a
    0.846 — perto do limiar de auto-aceitação (0.85) só por "per capita"
    dominar o alinhamento de partial_ratio; "gdp" (a palavra que distingue
    o TÓPICO) não aparece em lado nenhum do candidato. Sem o catálogo ter
    "GDP per capita" de facto, o score devia ficar bem abaixo do limiar,
    nunca perto de auto-aceitar um indicador sem relação nenhuma com GDP."""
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
    """ADR 36 — usado por RegionMembershipBundle para nomear os membros
    de um grupo, sem passar pela cascata de resolução (lookup direto por
    código já conhecido, não uma query)."""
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
    """Regressão: verificado ao vivo que partial_ratio sozinho, contra uma
    frase completa (não só "Congo" isolado), deixava "Togo" (nome curto)
    pontuar mais alto (0.75) que "Congo, Rep." (0.588) por coincidência de
    alinhamento de caracteres — e "Congo, Dem. Rep." nem aparecia no
    top-3. A camada de substring (palavras >=4 letras como fronteira de
    palavra) corrige isto: ambas as variantes de Congo ficam a 1.0."""
    countries = dict(_fake_countries)
    countries["TGO"] = {"name": "Togo", "iso2": "TG", "name_pt": "Togo"}
    _patch_countries_file(tmp_path, countries, monkeypatch)

    matches = resolve_country("Qual é o valor para o Congo?")

    assert {m.code for m in matches[:2]} == {"COD", "COG"}
    assert is_confident(matches) is False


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
    """Regressão: teste manual com 40 perguntas (ADR 9/10) mostrou que
    nomes de país em português sem semelhança com o inglês ("Itália",
    "Alemanha") não resolviam de forma nenhuma — nem "Germany" aparecia
    no top-5 contra "na Alemanha". Cada país passou a ter uma lista de
    variantes de nome (EN + PT); o melhor score entre variantes resolve."""
    _patch_countries_file(tmp_path, _fake_countries, monkeypatch)

    matches = resolve_country("Quantos hospitais existem na Alemanha?")

    assert matches[0] == ScoredMatch(code="DEU", name="Germany", score=1.0, method="fuzzy")
    assert is_confident(matches) is True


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


# --- ADR 12: múltiplas entidades por pergunta ---


def test_resolve_country_mentions_detects_two_distinct_entities(
    tmp_path, monkeypatch, _fake_countries
):
    """ "Brasil" e "Índia" batem certo por palavras DISJUNTAS -> duas
    menções distintas, cada uma resolvida sem ambiguidade nenhuma."""
    countries = dict(_fake_countries)
    countries["BRA"] = {"name": "Brazil", "iso2": "BR", "name_pt": "Brasil"}
    countries["IND"] = {"name": "India", "iso2": "IN", "name_pt": "Índia"}
    _patch_countries_file(tmp_path, countries, monkeypatch)

    mentions = resolve_country_mentions("Compara o Brasil e a Índia em 2021.")

    assert len(mentions) == 2
    resolved_codes = {mention[0].code for mention in mentions}
    assert resolved_codes == {"BRA", "IND"}
    for mention in mentions:
        assert len(mention) == 1
        assert mention[0].method == "exact"
        assert is_confident(mention) is True


def test_resolve_country_mentions_congo_stays_a_single_ambiguous_mention(
    tmp_path, monkeypatch, _fake_countries
):
    """ "Congo" bate certo pela MESMA palavra em dois países -> continua
    UMA menção ambígua (não duas entidades distintas)."""
    _patch_countries_file(tmp_path, _fake_countries, monkeypatch)

    mentions = resolve_country_mentions("Qual é o valor para o Congo?")

    assert len(mentions) == 1
    assert {m.code for m in mentions[0]} == {"COD", "COG"}
    assert is_confident(mentions[0]) is False


def test_resolve_country_mentions_single_entity_stays_one_confident_mention(
    tmp_path, monkeypatch, _fake_countries
):
    _patch_countries_file(tmp_path, _fake_countries, monkeypatch)

    mentions = resolve_country_mentions("Qual foi a emissão de CO2 per capita de Portugal em 2021?")

    assert len(mentions) == 1
    assert mentions[0][0].code == "PRT"
    assert is_confident(mentions[0]) is True


def test_resolve_country_mentions_no_literal_hits_falls_back_to_single_fuzzy_mention(
    tmp_path, monkeypatch, _fake_countries
):
    _patch_countries_file(tmp_path, _fake_countries, monkeypatch)

    mentions = resolve_country_mentions("quanto emite o país mais poluente da região")

    assert len(mentions) == 1
    assert len(mentions[0]) > 1  # top_k normal, não um grupo literal


@pytest.mark.asyncio
async def test_resolve_indicator_mentions_detects_two_exact_codes():
    rows = [
        _FakeIndicatorRow("SP.DYN.LE00.IN", "Life expectancy at birth, total (years)"),
        _FakeIndicatorRow("SI.POV.GINI", "Gini index"),
    ]
    session = MagicMock()
    session.scalars = AsyncMock(return_value=MagicMock(all=lambda: rows))

    with patch.object(
        resolution, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
    ):
        mentions = await resolve_indicator_mentions(
            "Quero SP.DYN.LE00.IN e SI.POV.GINI para o Brasil"
        )

    assert len(mentions) == 2
    resolved_codes = {mention[0].code for mention in mentions}
    assert resolved_codes == {"SP.DYN.LE00.IN", "SI.POV.GINI"}
    for mention in mentions:
        assert mention[0].method == "exact"


@pytest.mark.asyncio
async def test_resolve_indicator_mentions_single_code_stays_one_mention():
    rows = [_FakeIndicatorRow("AG.LND.PFLS.HA", "Primary Forest Loss")]
    session = MagicMock()
    session.scalars = AsyncMock(return_value=MagicMock(all=lambda: rows))

    with patch.object(
        resolution, "get_session_factory", return_value=lambda: _FakeSessionCM(session)
    ):
        mentions = await resolve_indicator_mentions("AG.LND.PFLS.HA")

    assert len(mentions) == 1
    assert mentions[0] == [
        ScoredMatch(code="AG.LND.PFLS.HA", name="Primary Forest Loss", score=1.0, method="exact")
    ]


def test_resolve_country_mentions_typo_alongside_a_literal_hit_is_not_dropped(
    tmp_path, monkeypatch, _fake_countries
):
    """Regressão (ADR 13, docs/decisions.md): verificado ao vivo que
    "Brasil e Portgal" só devolvia o Brasil — o "Portgal" (typo de
    Portugal) desaparecia silenciosamente porque, havendo pelo menos um
    hit literal (Brasil), o código deixava de tentar fuzzy para o resto
    da query. Corrigido: depois dos clusters literais, corre fuzzy sobre
    os candidatos ainda não capturados; se sobrar do threshold normal,
    entra como mais uma menção."""
    countries = dict(_fake_countries)
    countries["BRA"] = {"name": "Brazil", "iso2": "BR", "name_pt": "Brasil"}
    _patch_countries_file(tmp_path, countries, monkeypatch)

    mentions = resolution.resolve_country_mentions("SI.POV.GINI para o Brasil e a Portgal.")

    assert len(mentions) == 2
    resolved_codes = {mention[0].code for mention in mentions if is_confident(mention)}
    assert resolved_codes == {"BRA", "PRT"}


def test_resolve_country_mentions_no_confident_leftover_stays_single_mention(
    tmp_path, monkeypatch, _fake_countries
):
    """Um hit literal (Portugal) + resto da query sem nenhum candidato
    fuzzy confiante entre os restantes (Congo/Alemanha/Itália) -> não
    inventa uma segunda menção só porque sobrou texto."""
    _patch_countries_file(tmp_path, _fake_countries, monkeypatch)

    mentions = resolution.resolve_country_mentions(
        "Portugal e mais qualquer coisa aleatória sem nenhum país lá dentro"
    )

    assert len(mentions) == 1
    assert mentions[0][0].code == "PRT"


# --- ADR 32: descrição curta para desambiguar indicadores parecidos ---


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
    """Achado ao vivo (ADR 32): um corte cego em [:200] partia palavras a
    meio ("standardized to carbon dioxi..."). Nunca deve cortar a meio de
    uma palavra."""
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

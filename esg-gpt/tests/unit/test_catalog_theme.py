"""O catálogo por tema: a ferramenta e a moldura da pergunta (ADR 440)."""

import pytest

from src.agents import tools_registry
from src.api import chat
from src.tools import indicator_themes


def test_every_theme_has_an_id_and_a_label_in_every_language():
    from src.i18n import catalog

    assert set(indicator_themes.THEME_IDS) == set(indicator_themes.THEMES)
    for ident in indicator_themes.THEME_IDS.values():
        assert indicator_themes.theme_by_id(ident) is not None
        traducoes = catalog._REPORT_MESSAGES[f"theme_{ident}"]
        assert set(catalog.SUPPORTED_LOCALES) <= set(traducoes)


def test_the_theme_question_has_its_own_frame():
    pergunta = chat._pergunta_da_clarificacao({"type": "catalog_theme"}, "pt")
    assert pergunta == "De que tema quer ver os indicadores?"


@pytest.mark.asyncio
async def test_an_unknown_theme_is_not_guessed():
    resultado = await tools_registry.list_catalog_indicators({"theme": "Sports"}, {})
    assert resultado.content["choose_theme"] is True


def test_the_tool_offers_exactly_our_themes():
    esquema = next(
        e for e in tools_registry.TOOL_SCHEMAS if e["function"]["name"] == "list_catalog_indicators"
    )
    tema = esquema["function"]["parameters"]["properties"]["theme"]
    # O modo estrito junta `None` a um parâmetro opcional.
    assert [t for t in tema["enum"] if t] == list(indicator_themes.THEMES)

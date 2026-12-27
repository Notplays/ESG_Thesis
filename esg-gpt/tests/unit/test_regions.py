"""Unit tests for src/tools/regions.py.

is_valid_region_code is defense in depth: nothing was ever observed to
invent a region_code outside the known list, but get_region_members would
raise an unhandled KeyError if it did — validated here in isolation.
"""

from src.tools import regions


def test_is_valid_region_code_accepts_known_code():
    assert regions.is_valid_region_code("EU") is True


def test_is_valid_region_code_rejects_unknown_code():
    assert regions.is_valid_region_code("NOT_A_REAL_REGION") is False


def test_is_valid_region_code_rejects_none():
    assert regions.is_valid_region_code(None) is False


def test_a_word_of_a_group_name_resembles_the_group():
    codigos = [c for c, _, s in regions.resolve_region("Africa") if s >= 0.6]
    assert "WB_SUB_SAHARAN_AFRICA" in codigos


async def test_africa_offers_groups_not_two_countries():
    from src.agents import tools_registry

    estado = {
        "trace_id": "t",
        "tool_call_results": {},
        "resolved_indicator_codes": [],
        "resolved_country_codes": [],
        "messages": [],
        "locale": "en",
        "rewritten": None,
    }
    resultado = await tools_registry.TOOL_DISPATCH["resolve_countries_in_question"](
        {"mentions": ["Africa", "South Africa", "Europe"]}, estado
    )
    africa, africa_do_sul, europa = resultado.content["mentions"]
    assert africa.get("is_region") is True
    assert "WB_SUB_SAHARAN_AFRICA" in [c["code"] for c in africa["candidates"]]
    assert africa_do_sul["confident"] and africa_do_sul["candidates"][0]["code"] == "ZAF"
    assert europa["confident"] and europa["candidates"][0]["code"] == "EUU"

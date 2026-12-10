"""The themes shown to people cover the catalogue exactly, once each."""

import json
import pathlib

from src.tools.indicator_themes import THEMES, as_text

ESG = json.loads((pathlib.Path(__file__).parents[2] / "scripts/esg_indicators.json").read_text())


def test_every_esg_indicator_appears_in_exactly_one_theme() -> None:
    codes = [code for theme in THEMES.values() for code in theme]
    assert len(codes) == len(set(codes))
    assert set(codes) == set(ESG)


def test_the_text_form_names_every_theme() -> None:
    text = as_text()
    assert all(theme in text for theme in THEMES)

"""Unit tests for scripts/generate_indicator_corpus_doc.py (ADR 27/30/31).

Only the pure render functions are tested — _fetch_all/main need a real
Postgres with indicator_catalog populated to mean anything (exercised
live when the script actually ran, docs/decisions.md ADR 31), same split
already used elsewhere in this project between DB-touching and pure
logic (e.g. src/tools/resolution.py's cascade functions vs. its loaders).

IndicatorCatalog is instantiated directly (no session) — a plain
SQLAlchemy declarative object works fine as a Python value holder
without ever touching the DB.
"""

from scripts.generate_indicator_corpus_doc import _render_indicator_section, _render_overview
from src.models.db import IndicatorCatalog


def _row(**overrides) -> IndicatorCatalog:
    defaults = {
        "indicator_code": "EN.ATM.CO2E.PC",
        "name": "CO2 emissions (metric tons per capita)",
        "unit": None,
        "source_note": None,
        "source_organization": None,
        "topics": None,
        "long_definition": None,
        "periodicity": None,
        "aggregation_method": None,
        "development_relevance": None,
        "limitations_and_exceptions": None,
        "statistical_methodology": None,
        "other_notes": None,
    }
    defaults.update(overrides)
    return IndicatorCatalog(**defaults)


def test_render_overview_counts_total_and_topics():
    rows = [
        _row(indicator_code="A", topics=[{"id": "6", "value": "Environment"}]),
        _row(indicator_code="B", topics=[{"id": "6", "value": "Environment"}]),
        _row(indicator_code="C", topics=[{"id": "19", "value": "Climate Change"}]),
    ]
    doc = _render_overview(rows)

    assert "**Total indicators:** 3" in doc
    assert "- Environment: 2" in doc
    assert "- Climate Change: 1" in doc
    assert "`A`" in doc and "`B`" in doc and "`C`" in doc


def test_render_overview_lists_codes_sorted():
    rows = [_row(indicator_code="Z.CODE", name="Z"), _row(indicator_code="A.CODE", name="A")]
    doc = _render_overview(rows)

    assert doc.index("`A.CODE`") < doc.index("`Z.CODE`")


def test_render_indicator_section_uses_long_definition_when_present():
    row = _row(long_definition="Rich definition.", source_note="Short note.")
    section = _render_indicator_section(row)

    assert "Rich definition." in section
    assert "Short note." not in section


def test_render_indicator_section_falls_back_to_source_note():
    row = _row(long_definition=None, source_note="Short note.")
    section = _render_indicator_section(row)

    assert "Short note." in section


def test_render_indicator_section_keeps_methodology_and_other_notes_separate():
    """ADR 30 — confirmado ao vivo que não são sinónimos (alguns
    indicadores têm os dois, com conteúdo diferente); o documento nunca
    pode fundir os dois numa só secção."""
    row = _row(
        statistical_methodology="Formal methodology text.",
        other_notes="Supplementary notes text.",
    )
    section = _render_indicator_section(row)

    assert "### Statistical concept and methodology" in section
    assert "Formal methodology text." in section
    assert "### Other notes" in section
    assert "Supplementary notes text." in section


def test_render_indicator_section_omits_missing_fields_gracefully():
    """SH.STA.OWAD.ZS real (ADR 30) — sem statistical_methodology nem
    other_notes, nenhuma secção vazia ou cabeçalho órfão deve aparecer."""
    row = _row(long_definition="Some definition.")
    section = _render_indicator_section(row)

    assert "### Statistical concept and methodology" not in section
    assert "### Other notes" not in section
    assert "### Aggregation method" not in section
    assert "### Limitations and exceptions" not in section
    assert "### Development relevance" not in section

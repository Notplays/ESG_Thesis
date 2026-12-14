"""Os sinais tipográficos que o modelo trunca para caracteres de controlo (2026-12-10)."""

import pytest

from src.agents.report import sem_controlos


@pytest.mark.parametrize(
    ("truncado", "esperado"),
    [
        ("I\x19ll listen", "I’ll listen"),
        ("\x1cquoted\x1d", "“quoted”"),
        ("\x18single\x19", "‘single’"),
        ("2010\x132020", "2010–2020"),
        ("a\x14b", "a—b"),
    ],
)
def test_truncated_typographic_marks_are_restored(truncado: str, esperado: str) -> None:
    assert sem_controlos(truncado) == esperado


def test_other_control_characters_are_removed_but_whitespace_stays() -> None:
    assert sem_controlos("a\x07b\x00c\nd\te\rf") == "abc\nd\te\rf"


def test_plain_text_is_unchanged() -> None:
    texto = "Portugal emitted 4.2 t per person in 2022 — down from 2010’s “peak”."
    assert sem_controlos(texto) == texto


def test_an_analysis_result_written_in_full_is_rounded_by_the_server():
    """ADR 445: "-0.16747644784340657" numa de três corridas, com `write_as` dito."""
    from src.agents.report import com_as_analises_arredondadas

    estado = {"tool_call_results": {"a": {"output": -0.16747644784340657, "write_as": "-0.17"}}}
    texto = "The correlation is -0.16747644784340657 across 0.123456789 things."
    assert com_as_analises_arredondadas(texto, estado) == (
        "The correlation is -0.17 across 0.123456789 things."
    )

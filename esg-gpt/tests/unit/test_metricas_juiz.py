"""As fórmulas das métricas descritivas do juiz (evals/metricas_juiz.py, ADR 434)."""

import pytest

from evals import metricas_juiz as mj


def test_context_precision_rewards_relevant_excerpts_first():
    assert mj.precisao_media([True, True, False]) == pytest.approx(1.0)
    # O mesmo excerto relevante, mas em 3.º: P@3 = 1/3.
    assert mj.precisao_media([False, False, True]) == pytest.approx(1 / 3)
    assert mj.precisao_media([True, False, True]) == pytest.approx((1 + 2 / 3) / 2)


def test_context_precision_without_relevant_excerpts_is_zero():
    assert mj.precisao_media([False, False]) == 0.0


def test_answer_relevancy_counts_ambiguous_as_relevant_and_skips_unjudged():
    assert mj.relevancia(["yes", "idk", "no", None]) == pytest.approx(2 / 3)
    assert mj.relevancia([None]) is None


def test_server_footers_are_cut_with_the_catalog_texts():
    resposta = (
        "A seca reduz a produção. Foram retiradas 1 afirmação(ões) que as fontes consultadas "
        "não sustentam. Fontes consultadas: - Relatório (2025) — 1.1."
    )
    assert mj.sem_rodapes(resposta) == "A seca reduz a produção."
    assert mj.sem_rodapes("Sources consulted: - X") == ""
    assert mj.sem_rodapes("Sem rodapé.") == "Sem rodapé."

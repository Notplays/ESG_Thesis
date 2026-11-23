"""As métricas da H3 (evals/metricas_recuperacao.py, ADR 343)."""

import pytest

from evals import metricas_recuperacao as m


def test_more_gold_than_slots_caps_plain_recall_but_not_the_capped_one():
    # I-05: seis chunks-ouro, os três primeiros lugares todos ouro.
    posicoes = [[1, 2, 3, 4, 5, 7]]
    assert m.recall_at_k(posicoes, 3) == pytest.approx(0.5)
    assert m.capped_recall_at_k(posicoes, 3) == pytest.approx(1.0)


def test_with_few_gold_both_recalls_agree():
    posicoes = [[2, 9]]
    assert m.recall_at_k(posicoes, 3) == m.capped_recall_at_k(posicoes, 3) == pytest.approx(0.5)


def test_mrr_and_hit_read_the_first_gold():
    posicoes = [[1, 4], [5], [3, 7]]
    assert m.mrr(posicoes) == pytest.approx((1 + 1 / 5 + 1 / 3) / 3)
    assert m.hit_at_k(posicoes, 3) == pytest.approx(2 / 3)


def test_a_question_without_gold_is_left_out_of_the_mean():
    assert m.capped_recall_at_k([[1], []], 3) == pytest.approx(1.0)
    assert m.mrr([]) == 0.0


def test_todas_reports_every_metric():
    assert set(m.todas([[1, 2]])) == {
        "recall_at_10",
        "recall_at_3",
        "capped_recall_at_3",
        "mrr",
        "hit_at_3",
    }

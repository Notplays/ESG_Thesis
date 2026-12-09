"""As métricas da H3 (evals/metricas_recuperacao.py, ADR 343)."""

import math

import pytest

from evals import metricas_recuperacao as m


def test_more_gold_than_slots_caps_plain_recall_but_not_the_capped_one():
    # I-05: seis chunks-ouro, os três primeiros lugares todos ouro.
    perguntas = [([1, 2, 3, 4, 5, 7], 6)]
    assert m.recall_at_k(perguntas, 3) == pytest.approx(0.5)
    assert m.capped_recall_at_k(perguntas, 3) == pytest.approx(1.0)


def test_gold_never_retrieved_counts_as_missed():
    """O defeito dos scripts até 2026-11-23: I-03 tinha 2 chunks-ouro e só 1 era
    trazido, e o Recall@10 saía 1.0 por dividir pelas posições encontradas."""
    assert m.recall_at_k([([5], 2)], 10) == pytest.approx(0.5)
    assert m.mrr([([], 1)]) == 0.0
    assert m.hit_at_k([([], 1)], 3) == 0.0


def test_mrr_and_hit_read_the_first_gold():
    perguntas = [([1, 4], 2), ([5], 1), ([3, 7], 2)]
    assert m.mrr(perguntas) == pytest.approx((1 + 1 / 5 + 1 / 3) / 3)
    assert m.hit_at_k(perguntas, 3) == pytest.approx(2 / 3)


def test_a_question_without_gold_is_left_out_of_the_mean():
    assert m.capped_recall_at_k([([1], 1), ([], 0)], 3) == pytest.approx(1.0)
    assert m.mrr([]) == 0.0


def test_more_positions_than_gold_is_an_error():
    with pytest.raises(ValueError):
        m.recall_at_k([([1, 2], 1)], 3)


def test_todas_reports_every_metric():
    assert set(m.todas([([1, 2], 2)])) == {
        "recall_at_10",
        "recall_at_3",
        "capped_recall_at_3",
        "mrr",
        "hit_at_3",
    }


def test_precision_divides_by_k_not_by_gold():
    assert m.precision_at_k([([1, 4], 3)], 3) == pytest.approx(1 / 3)
    assert m.precision_at_k([([1, 2, 3], 3)], 10) == pytest.approx(0.3)


def test_ndcg_is_one_when_gold_fills_the_first_places():
    assert m.ndcg_at_k([([1, 2], 2)], 10) == pytest.approx(1.0)
    # Mais ouro do que lugares: o ideal são os k primeiros lugares.
    assert m.ndcg_at_k([([1, 2, 3, 5], 6)], 3) == pytest.approx(1.0)


def test_ndcg_rewards_moving_gold_up_even_inside_the_same_top_k():
    """O que o reranker faz com stage1_top_k=10: o Recall@10 não muda, o NDCG@10 sim."""
    baixo, alto = [([9], 1)], [([1], 1)]
    assert m.recall_at_k(baixo, 10) == m.recall_at_k(alto, 10)
    assert m.ndcg_at_k(baixo, 10) == pytest.approx(1 / math.log2(10))
    assert m.ndcg_at_k(alto, 10) == pytest.approx(1.0)

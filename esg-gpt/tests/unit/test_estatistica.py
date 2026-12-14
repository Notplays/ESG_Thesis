"""O script de estatística das hipóteses, contra valores calculados à mão.

Os números da tese saem daqui; cada teste fixa um resultado que se confirma
num papel (ADR 382)."""

import math

import pytest

from evals import estatistica as e

# --- McNemar exato -----------------------------------------------------------


def test_mcnemar_10_vs_2_by_hand():
    """2 · P(X ≤ 2 | n=12, p=½) = 2 · (1 + 12 + 66) / 4096 = 158/4096."""
    assert e.mcnemar_exato(10, 2) == pytest.approx(158 / 4096)
    assert e.mcnemar_exato(2, 10) == pytest.approx(158 / 4096)


def test_mcnemar_without_discordant_pairs_is_no_evidence():
    assert e.mcnemar_exato(0, 0) == 1.0


def test_mcnemar_balanced_is_capped_at_one():
    assert e.mcnemar_exato(3, 3) == 1.0


def test_mcnemar_4_vs_0_is_the_adr_260_value():
    """ADR 260: 4 pares discordantes, todos no mesmo sentido → p = 0,125."""
    assert e.mcnemar_exato(4, 0) == pytest.approx(0.125)


# --- Holm ---------------------------------------------------------------------


def test_holm_by_hand():
    """0,01·3 = 0,03; 0,03·2 = 0,06; 0,04·1 = 0,04 → monótono: 0,06."""
    assert e.holm([0.01, 0.03, 0.04]) == pytest.approx([0.03, 0.06, 0.06])


def test_holm_keeps_input_order():
    assert e.holm([0.04, 0.01, 0.03]) == pytest.approx([0.06, 0.03, 0.06])


def test_holm_never_exceeds_one():
    assert e.holm([0.6, 0.9]) == pytest.approx([1.0, 1.0])


# --- bootstrap ----------------------------------------------------------------


def test_bootstrap_of_a_constant_difference_has_zero_width():
    pares = [(1.0, 3.0), (2.0, 4.0), (5.0, 7.0)]
    diff, baixo, alto = e.bootstrap_diferenca(pares, n=500)
    assert (diff, baixo, alto) == pytest.approx((2.0, 2.0, 2.0))


def test_bootstrap_interval_contains_the_observed_difference():
    pares = [(0.0, 1.0)] * 10 + [(1.0, 1.0)] * 10 + [(1.0, 0.0)] * 2
    diff, baixo, alto = e.bootstrap_diferenca(pares, n=2000)
    assert diff == pytest.approx(8 / 22)
    assert baixo < diff < alto
    assert baixo > 0  # 10 contra 2 discordantes: o IC não cruza o zero


def test_bootstrap_is_reproducible():
    pares = [(float(i % 3), float(i % 5)) for i in range(30)]
    assert e.bootstrap_diferenca(pares, n=300) == e.bootstrap_diferenca(pares, n=300)


def test_percentile_difference_is_not_the_percentile_of_differences():
    """p50 de (10, 20, 30) − p50 de (1, 2, 3) = 18."""
    diff, _, _ = e.bootstrap_diferenca([(1, 10), (2, 20), (3, 30)], qual="p50", n=50)
    assert diff == pytest.approx(18.0)


def test_percentile_interpolates_linearly():
    assert e._estatistica([1, 2, 3, 4], "p50") == pytest.approx(2.5)
    assert e._estatistica(list(range(1, 21)), "p95") == pytest.approx(19.05)


# --- resumo por caso -----------------------------------------------------------


def test_binary_case_is_the_majority_and_a_tie_does_not_pass():
    assert e.por_caso([1, 1, 0], "binaria") == 1.0
    assert e.por_caso([1, 0, 0], "binaria") == 0.0
    assert e.por_caso([1, 0], "binaria") == 0.0
    assert e.por_caso([1, None, None], "binaria") == 1.0


def test_continuous_case_is_the_mean_and_empty_is_none():
    assert e.por_caso([1.0, 2.0, 6.0], "continua") == pytest.approx(3.0)
    assert e.por_caso([None, None], "continua") is None


# --- métricas -------------------------------------------------------------------


def test_numeric_outcome_metrics():
    assert e._desfecho("correto")({"desfecho": "correto"}, {}) == 1.0
    assert e._desfecho("errado")({"desfecho": "absteve_se"}, {}) == 0.0
    assert e._desfecho("errado")({"desfecho": None}, {}) is None


def test_judge_metrics_do_not_apply_without_sentence_check():
    assert e._juiz_interveio({"verificacao_frases": []}, {}) is None
    r = {
        "verificacao_frases": [
            {"reescritas": 0, "retiradas": 1, "afirmacoes": 4, "afirmacoes_sustentadas": 3},
            {"reescritas": 0, "retiradas": 0, "afirmacoes": 4, "afirmacoes_sustentadas": 4},
        ]
    }
    assert e._juiz_interveio(r, {}) == 1.0
    assert e._fidelidade(r, {}) == pytest.approx(7 / 8)


def test_declared_unverified_is_not_a_flagged_sentence():
    assert e._frase_sinalizada({"frases_sinalizadas": {"declared_unverified": 2}}, {}) == 0.0
    assert e._frase_sinalizada({"frases_sinalizadas": {"reference_mismatches": 1}}, {}) == 1.0


def test_retrieval_metrics_read_the_h3_measurement_record():
    r = {"id": "HI-01", "posicoes_ouro": [1, 3], "total_ouro": 3}
    assert e._pergunta_de_recuperacao(r, {}) == ([1, 3], 3)
    # Um registo do run_full não serve: só tem os excertos entregues.
    assert e._pergunta_de_recuperacao({"recuperados": [[{"chunk_id": "a"}]]}, {}) is None
    rec = e._recuperacao(lambda q: e.metricas_recuperacao.capped_recall_at_k(q, 3))
    assert rec(r, {}) == pytest.approx(2 / 3)


def test_h3_retrieval_metrics_come_from_the_measurement_and_the_rest_from_the_run():
    casos = {f"HI-{i}": {"id": f"HI-{i}", "type": "interpretive"} for i in range(4)}
    medicao = {
        "C0": [{"id": f"HI-{i}", "posicoes_ouro": [], "total_ouro": 2} for i in range(4)],
        "C1": [{"id": f"HI-{i}", "posicoes_ouro": [1], "total_ouro": 2} for i in range(4)],
    }
    res = e.analisar({}, casos, recuperacao=medicao)
    nomes = {r["metrica"] for r in res}
    assert "recall3_normalizado" in nomes and "hit3" in nomes
    assert "juiz_interveio" not in nomes  # sem corridas, as de ponta a ponta saltam
    hit = next(r for r in res if r["metrica"] == "hit3")
    assert (hit["b"], hit["c"], hit["n"]) == (4, 0, 4)
    principal = next(r for r in res if r["metrica"] == "recall3_normalizado")
    assert principal["diferenca"] == pytest.approx(0.5)
    assert "p_holm" not in principal  # contínua: IC, sem p


# --- especificação ---------------------------------------------------------------


def test_every_comparison_has_exactly_one_principal_metric_first():
    for comp in e.COMPARACOES:
        principais = [m for m in comp.metricas if m.principal]
        assert len(principais) == 1, comp.hipotese
        assert comp.metricas[0].principal, comp.hipotese


def test_h1c_reports_error_and_gap_together():
    h1c = next(c for c in e.COMPARACOES if c.hipotese == "H1c")
    nomes = [m.nome for m in h1c.metricas]
    assert nomes[:2] == ["erro_numerico", "lacuna"]


# --- de ponta a ponta --------------------------------------------------------------


def _registo(cid: str, desfecho: str, **extra) -> dict:
    return {"id": cid, "desfecho": desfecho, "passou": desfecho == "correto", **extra}


def test_analysis_pairs_cases_excludes_429_and_touched_and_applies_holm():
    casos = {f"L-{i}": {"id": f"L-{i}", "type": "lookup"} for i in range(12)}
    # 10 casos só o completo acerta, 2 só o isolado: b=10, c=2.
    isolado = [_registo(f"L-{i}", "errado" if i < 10 else "correto") for i in range(12)]
    completo = [_registo(f"L-{i}", "correto" if i < 10 else "errado") for i in range(12)]
    # Um 429 no completo não pode contar como nada.
    completo.append({"id": "L-0", "nao_avaliado": "429"})
    res = e.analisar({"isolado": isolado, "completo": completo}, casos)
    acerto = next(r for r in res if r["hipotese"] == "H1" and r["metrica"] == "acerto_numerico")
    assert (acerto["b"], acerto["c"], acerto["n"]) == (10, 2, 12)
    assert acerto["p"] == pytest.approx(158 / 4096)
    assert acerto["p_holm"] == pytest.approx(158 / 4096)  # única principal da família
    sem = e.analisar({"isolado": isolado, "completo": completo}, casos, excluir={"L-0", "L-11"})
    acerto = next(r for r in sem if r["hipotese"] == "H1" and r["metrica"] == "acerto_numerico")
    assert (acerto["b"], acerto["c"], acerto["n"]) == (9, 1, 10)
    assert acerto["p"] == pytest.approx(2 * 11 / 1024)


def test_missing_conditions_skip_the_comparison():
    assert e.analisar({"completo": []}, {}) == []


def test_h2_descriptives():
    regs = [
        {"id": "a", "tools": ["x", "y"], "recusas": [{"reason": "r1", "outcome": "rewritten"}]},
        {"id": "b", "tools": ["x"], "motivo_terminal": "cost_budget_exceeded", "recusas": []},
        {"id": "c", "nao_avaliado": "429"},
    ]
    d = e.descritivas_h2(regs)
    assert d["H2b"]["chamadas_por_caso"]["max"] == 2
    assert d["H2b"]["motivos_terminais"] == {"cost_budget_exceeded": 1}
    assert d["H2c"] == {
        "casos_com_recusa": 1,
        "recusas": 1,
        "por_motivo": {"r1": 1},
        "desfecho": {"rewritten": 1},
    }
    assert not math.isnan(d["H2b"]["chamadas_por_caso"]["p50"])


def test_every_h3_retrieval_metric_reads_the_measurement():
    recuperacao = {"recall3_normalizado", "recall10", "recall3", "mrr", "hit3"}
    for comp in e.COMPARACOES:
        for m in comp.metricas:
            assert (m.fonte == "recuperacao") == (m.nome in recuperacao), (comp.hipotese, m.nome)


def test_h3_measurement_interleaves_countries_and_cuts_at_ten():
    from scripts.thesis import measure_h3

    assert measure_h3.intercalar([["a", "b", "c"], ["x", "a", "y"]]) == ["a", "x", "b", "c", "y"]
    assert measure_h3.posicoes([f"c{i}" for i in range(15)], {"c0", "c12"}) == [1]
    manifesto = {"ccdr_x.pdf": ["ZAF"], "synth.pdf": ["multi"]}
    assert measure_h3.paises_do_caso({"expected_documents": ["synth.pdf"]}, manifesto) == []
    caso = {"expected_documents": ["ccdr_x.pdf", "synth.pdf"]}
    assert measure_h3.paises_do_caso(caso, manifesto) == ["ZAF"]

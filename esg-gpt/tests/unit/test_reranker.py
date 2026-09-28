"""Unit tests for src/tools/reranker.py.

O modelo real não é carregado: o que se verifica aqui é a conversão de escala
e o contrato da função. A qualidade do modelo mede-se contra o golden dataset.
"""

from unittest.mock import MagicMock, patch

import pytest

from src.tools import reranker


def test_logits_become_probabilities_without_changing_the_order():
    """A sigmoide é monótona, por isso a ORDEM não muda — o que muda é a escala
    ser comparável entre perguntas, sem o que um limiar absoluto (§6.8) não
    significa nada."""
    logits = [6.65, 5.32, -1.05, -7.02]
    valores = [reranker._probability(x) for x in logits]

    assert valores == sorted(valores, reverse=True)
    assert all(0.0 <= v <= 1.0 for v in valores)
    assert valores[0] > 0.99 and valores[-1] < 0.01


def test_a_very_negative_logit_does_not_overflow():
    """exp(-logit) transborda para logits muito negativos, e um excerto
    irrelevante é exactamente onde eles aparecem."""
    assert reranker._probability(-800.0) == pytest.approx(0.0)
    assert reranker._probability(800.0) == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_no_texts_loads_no_model():
    """Carregar um cross-encoder para pontuar zero pares custaria ~10s e a
    memória do modelo por nada."""
    with patch("src.tools.reranker._load") as carregar:
        assert await reranker.score("q", []) == []

    carregar.assert_not_called()


@pytest.mark.asyncio
async def test_each_text_is_scored_against_the_query_in_order():
    modelo = MagicMock()
    modelo.predict.return_value = [1.0, -1.0]

    with patch("src.tools.reranker._load", return_value=modelo):
        valores = await reranker.score("porquê?", ["a", "b"])

    assert modelo.predict.call_args.args[0] == [("porquê?", "a"), ("porquê?", "b")]
    assert valores[0] > 0.5 > valores[1]


def test_the_default_model_is_multilingual():
    """Um reranker treinado só em inglês reordenaria pior precisamente nos casos
    em que a pergunta e o documento não estão na mesma língua — o caso normal
    num corpus e num público de 47 línguas."""
    assert "mmarco" in reranker.DEFAULT_MODEL or "multilingual" in reranker.DEFAULT_MODEL

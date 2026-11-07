"""Unit tests for src/tools/reranker.py.

O modelo real não é carregado: o que se verifica aqui é a conversão de escala
e o contrato da função. A qualidade do modelo mede-se contra o golden dataset.
"""

from unittest.mock import AsyncMock, MagicMock, patch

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


# --------------------------------------------------------------------------
# `preload` — o modelo em segundo plano no arranque (ADR 265)
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_preload_does_nothing_when_the_reranker_is_disabled():
    """A condição C0 da ablação da H3 desliga o reranker. Carregar o modelo ali
    seria pagar 11.3s e a memória por uma peça que não vai ser usada."""
    with patch.dict("os.environ", {"RERANK_ENABLED": "false"}):
        assert await reranker.preload() is False


@pytest.mark.asyncio
async def test_preload_loads_the_model_off_the_event_loop():
    """`asyncio.to_thread` porque o carregamento é CPU-bound e síncrono:
    chamá-lo no laço bloquearia o servidor 11 segundos, que é exactamente o que
    este pré-carregamento existe para evitar."""
    carregado = []
    with (
        patch.dict("os.environ", {"RERANK_ENABLED": "true"}),
        patch.object(reranker, "_load", lambda: carregado.append(True)),
    ):
        assert await reranker.preload() is True
    assert carregado == [True]


@pytest.mark.asyncio
async def test_a_preload_failure_never_breaks_the_startup():
    """Degrada para o carregamento tardio, que é o comportamento anterior. Um
    reranker que não carrega é um Knowledge Mode a mais, não um turno morto."""

    def explode():
        raise RuntimeError("huggingface offline")

    with (
        patch.dict("os.environ", {"RERANK_ENABLED": "true"}),
        patch.object(reranker, "_load", explode),
    ):
        assert await reranker.preload() is False


@pytest.mark.asyncio
async def test_the_app_startup_does_not_await_the_model():
    """O healthcheck do compose não pode depender de um download do
    HuggingFace — era uma das duas razões pelas quais o carregamento era
    tardio, e continua de pé."""
    import asyncio

    from src.api import main

    lento = asyncio.Event()

    async def nunca_termina():
        await lento.wait()
        return True

    with (
        patch.object(main.reranker, "preload", nunca_termina),
        patch.object(main, "sync_users_from_env", AsyncMock()),
        patch.object(main, "refresh_user_cache", AsyncMock()),
    ):
        async with main.lifespan(None):
            # Chegámos aqui com o `preload` ainda a correr: o arranque não
            # esperou por ele.
            assert not lento.is_set()
        # E à saída a tarefa é recolhida em vez de ficar pendente.

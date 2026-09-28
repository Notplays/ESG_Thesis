"""Unit tests for src/agents/context_rag.py — o pipeline de recuperação e as
quatro condições da ablação da H3 (§7.1).

O reranker real nunca é carregado aqui: `reranker.score` é substituído por
pontuações fixas, porque o que estes testes verificam é a ORQUESTRAÇÃO (que
estágios correm, com que top-K, o que acontece abaixo do limiar), não a
qualidade do modelo — essa mede-se contra o golden dataset, não em unitário.
"""

from unittest.mock import AsyncMock, patch

import pytest

from src.agents import context_rag


def _bruto(chunk_id: str, texto: str = "excerto", score: float = 0.5) -> dict:
    return {
        "chunk_id": chunk_id,
        "text": texto,
        "score": score,
        "title": "CCDR",
        "context": "Capítulo 3",
    }


def _corpus(*ids: str):
    return patch("src.tools.qdrant.search_corpus", AsyncMock(return_value=[_bruto(i) for i in ids]))


def _condicao(**env):
    padroes = {"RETRIEVAL_MODE": "hybrid", "RERANK_ENABLED": "true", "HYDE_ENABLED": "false"}
    return patch.dict("os.environ", {**padroes, **env})


@pytest.mark.asyncio
async def test_the_baseline_runs_dense_only_and_skips_the_rerank():
    """C0: um só interruptor separa cada condição da seguinte — é isso que
    torna a ablação reproduzível a partir do mesmo binário."""
    with (
        _condicao(RETRIEVAL_MODE="dense", RERANK_ENABLED="false") as _,
        _corpus("c1", "c2") as busca,
        patch("src.tools.reranker.score", AsyncMock()) as pontuar,
    ):
        excertos, low_context = await context_rag.retrieve("porquê?")

    assert busca.await_args.kwargs["hybrid"] is False
    assert busca.await_args.kwargs["top_k"] == context_rag.STAGE1_TOP_K_WITHOUT_RERANK
    pontuar.assert_not_awaited()
    assert [e.chunk_id for e in excertos] == ["c1", "c2"]
    assert low_context is False


@pytest.mark.asyncio
async def test_the_rerank_reorders_and_cuts_to_three():
    """O estágio 1 traz dez para a §7.1 poder medir Recall@10; ao modelo vão
    três, que é o que ela mede depois do rerank."""
    with (
        _condicao(),
        _corpus("c1", "c2", "c3", "c4") as busca,
        patch("src.tools.reranker.score", AsyncMock(return_value=[0.10, 0.95, 0.80, 0.50])),
    ):
        excertos, low_context = await context_rag.retrieve("porquê?")

    assert busca.await_args.kwargs["top_k"] == context_rag.STAGE1_TOP_K_WITH_RERANK
    assert [e.chunk_id for e in excertos] == ["c2", "c3", "c4"]
    assert low_context is False


@pytest.mark.asyncio
async def test_the_stage_one_score_survives_beside_the_rerank_score():
    """Sobrescrevê-lo tornaria as duas fases inseparáveis na auditoria: a §7.1
    reporta Recall@10 sobre uma e Recall@3/MRR sobre a outra."""
    with (
        _condicao(),
        patch("src.tools.qdrant.search_corpus", AsyncMock(return_value=[_bruto("c1", score=0.71)])),
        patch("src.tools.reranker.score", AsyncMock(return_value=[0.88])),
    ):
        excertos, _ = await context_rag.retrieve("porquê?")

    assert (excertos[0].score, excertos[0].rerank_score) == (0.71, 0.88)


@pytest.mark.asyncio
async def test_nothing_above_the_threshold_is_low_context():
    """§6.8: o ramo que leva ao Knowledge Mode. Os excertos continuam a ser
    devolvidos — quem decide o que fazer com eles é quem chama, e a §7.1
    precisa de saber o que foi recuperado."""
    with (
        _condicao(),
        _corpus("c1", "c2"),
        patch("src.tools.reranker.score", AsyncMock(return_value=[0.39, 0.02])),
    ):
        excertos, low_context = await context_rag.retrieve("porquê?")

    assert low_context is True
    assert [e.chunk_id for e in excertos] == ["c1", "c2"]


@pytest.mark.asyncio
async def test_without_a_reranker_low_context_is_never_claimed():
    """A pontuação do estágio 1 não serve para o afirmar: o RRF funde POSIÇÕES,
    e a posição 1 de um conjunto irrelevante continua a ser a posição 1."""
    with _condicao(RERANK_ENABLED="false"), _corpus("c1"):
        _, low_context = await context_rag.retrieve("porquê?")

    assert low_context is False


@pytest.mark.asyncio
async def test_a_reranker_failure_degrades_to_the_stage_one_order():
    """Uma falha do modelo local não pode custar a recuperação inteira."""
    with (
        _condicao(),
        _corpus("c1", "c2", "c3", "c4"),
        patch("src.tools.reranker.score", AsyncMock(side_effect=RuntimeError("oom"))),
    ):
        excertos, low_context = await context_rag.retrieve("porquê?")

    assert [e.chunk_id for e in excertos] == ["c1", "c2", "c3"]
    assert low_context is False


@pytest.mark.asyncio
async def test_hyde_steers_the_retrieval_but_never_the_scoring():
    """O HyDE serve para ENCONTRAR candidatos; julgá-los contra o texto
    inventado premiaria o excerto que se parece com a invenção."""
    from src.models.contracts import HydeRewrite

    completion = type("C", (), {"parsed": HydeRewrite(hypothetical_answer="prosa inventada")})()

    with (
        _condicao(HYDE_ENABLED="true"),
        _corpus("c1") as busca,
        patch("src.tools.llm.complete", AsyncMock(return_value=completion)),
        patch("src.tools.reranker.score", AsyncMock(return_value=[0.9])) as pontuar,
    ):
        await context_rag.retrieve("porque caíram as emissões?")

    assert busca.await_args.args[0] == "prosa inventada"
    assert pontuar.await_args.args[0] == "porque caíram as emissões?"


@pytest.mark.asyncio
async def test_a_hyde_failure_falls_back_to_the_real_question():
    """Uma condição da ablação que não corre é um resultado em falta; uma
    pergunta sem resposta é um turno perdido para quem perguntou."""
    with (
        _condicao(HYDE_ENABLED="true"),
        _corpus("c1") as busca,
        patch("src.tools.llm.complete", AsyncMock(side_effect=RuntimeError("429"))),
        patch("src.tools.reranker.score", AsyncMock(return_value=[0.9])),
    ):
        await context_rag.retrieve("porquê?")

    assert busca.await_args.args[0] == "porquê?"


@pytest.mark.asyncio
async def test_an_empty_corpus_is_not_low_context():
    """Zero candidatos é ausência de cobertura, que o Knowledge Mode já trata
    pelo `excerpt_count`; `low_context` é sobre candidatos que existem e não
    servem. Confundi-los faria os dois contar a mesma coisa duas vezes."""
    with _condicao(), patch("src.tools.qdrant.search_corpus", AsyncMock(return_value=[])):
        excertos, low_context = await context_rag.retrieve("porquê?")

    assert (excertos, low_context) == ([], False)


def test_the_condition_is_recorded_so_a_recall_number_stays_interpretable():
    with _condicao(RETRIEVAL_MODE="dense", RERANK_ENABLED="true", HYDE_ENABLED="false"):
        assert context_rag.condition() == {
            "retrieval_mode": "dense",
            "rerank": True,
            "hyde": False,
            "stage1_top_k": context_rag.STAGE1_TOP_K_WITH_RERANK,
        }


def test_the_hyde_rewrite_type_stays_out_of_the_answer_path():
    """Confinamento verificado e não prometido: a resposta hipotética é texto
    inventado por um LLM, e se chegasse ao caminho da resposta o sistema estaria
    a citar uma alucinação com aparência de fonte."""
    import pathlib

    caminho_da_resposta = (
        "src/agents/verifier.py",
        "src/agents/report.py",
        "src/agents/grounding.py",
        "src/agents/orchestrator.py",
        "src/agents/value_refs.py",
        "src/api/chat.py",
    )
    for ficheiro in caminho_da_resposta:
        assert "HydeRewrite" not in pathlib.Path(ficheiro).read_text(), ficheiro

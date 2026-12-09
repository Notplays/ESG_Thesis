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

    # A tradução da pontuação está desligada aqui para isolar a variável: o que
    # este teste fixa é que o HyDE dirige a RECUPERAÇÃO e nunca a pontuação.
    with (
        _condicao(HYDE_ENABLED="true", RERANK_TRANSLATE="false"),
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
            "rerank_translate": True,
            "stage1_top_k": context_rag.STAGE1_TOP_K_WITH_RERANK,
            # A condição da H2a vive aqui pela mesma razão que as da H3: um
            # groundedness sem a configuração ao lado não é interpretável.
            "force_retrieval": False,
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


# --- a pergunta é pontuada em inglês (ADR 168) ---------------------------


def _traducao(texto: str):
    """A resposta do LLM à tradução, na forma que `llm.complete` devolve."""
    from src.agents.context_rag import _Translation

    return type("C", (), {"parsed": _Translation(english=texto)})()


@pytest.mark.asyncio
async def test_a_question_already_in_english_is_not_translated():
    """Uma chamada ao LLM por pesquisa não se paga para não fazer nada."""
    with (
        _condicao(),
        _corpus("c1"),
        patch("src.tools.reranker.score", AsyncMock(return_value=[0.9])),
        patch("src.tools.llm.complete", AsyncMock()) as traduzir,
    ):
        await context_rag.retrieve("What is holding back Ethiopia's energy transition?")

    traduzir.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_portuguese_question_is_scored_in_english():
    """Medido: a tradução não melhora a ordem — derruba os falsos positivos, e é
    isso que torna o limiar de low_context defensável (ADR 168)."""
    with (
        _condicao(),
        _corpus("c1"),
        patch("src.tools.reranker.score", AsyncMock(return_value=[0.9])) as pontuar,
        patch(
            "src.tools.llm.complete",
            AsyncMock(return_value=_traducao("How is deforestation linked to the Amazon economy?")),
        ),
    ):
        await context_rag.retrieve(
            "Como é que a desflorestação está ligada à economia da Amazónia?"
        )

    assert pontuar.await_args.args[0] == "How is deforestation linked to the Amazon economy?"


@pytest.mark.asyncio
async def test_the_translation_runs_with_minimal_reasoning():
    """ADR 349: uma tradução literal não precisa de raciocínio — ~2.8 s -> ~0.9 s."""
    with patch(
        "src.tools.llm.complete", AsyncMock(return_value=_traducao("Why so high?"))
    ) as completar:
        await context_rag.in_english("Porque é que está tão alto?")

    assert completar.await_args.kwargs["reasoning_effort"] == "minimal"


@pytest.mark.asyncio
async def test_the_retrieval_also_searches_in_english():
    """Invertido, e por medição (ADR 257). A versão anterior afirmava que "o
    índice é multilingue por construção" — meia verdade que deixou de bastar
    quando o estágio 1 passou a ser híbrido. O índice DENSO é multilingue: com
    a pergunta portuguesa encontra o excerto que responde, a 0.816. O ramo
    ESPARSO não pode ser: BM25 com termos portugueses contra um corpus inglês
    devolve lixo, e o RRF funde POSIÇÕES, pelo que 40 candidatos irrelevantes
    com posição 1, 2, 3... expulsam o acerto denso do top-10.

    Medido, pergunta portuguesa com filtro POL:
        estágio 1 denso    -> 0.816, excerto que responde presente
        estágio 1 híbrido  -> 0.091, excerto que responde AUSENTE
    O híbrido é pior do que o denso sozinho, e a tradução devolve-lhe 0.816."""
    with (
        _condicao(),
        _corpus("c1") as busca,
        patch("src.tools.reranker.score", AsyncMock(return_value=[0.9])),
        patch("src.tools.llm.complete", AsyncMock(return_value=_traducao("in english"))),
    ):
        await context_rag.retrieve("Que riscos climáticos tem Cabo Verde?")

    assert busca.await_args.args[0] == "in english"


@pytest.mark.asyncio
async def test_a_failed_translation_scores_with_the_original_question():
    """Uma falha de tradução custa um limiar menos fiável naquele turno, nunca a
    resposta."""
    with (
        _condicao(),
        _corpus("c1"),
        patch("src.tools.reranker.score", AsyncMock(return_value=[0.9])) as pontuar,
        patch("src.tools.llm.complete", AsyncMock(side_effect=RuntimeError("429"))),
    ):
        await context_rag.retrieve("Que riscos climáticos tem Cabo Verde?")

    assert pontuar.await_args.args[0] == "Que riscos climáticos tem Cabo Verde?"


@pytest.mark.asyncio
async def test_the_translation_can_be_switched_off_for_the_ablation():
    with (
        _condicao(RERANK_TRANSLATE="false"),
        _corpus("c1"),
        patch("src.tools.reranker.score", AsyncMock(return_value=[0.9])),
        patch("src.tools.llm.complete", AsyncMock()) as traduzir,
    ):
        await context_rag.retrieve("Que riscos climáticos tem Cabo Verde?")

    traduzir.assert_not_awaited()


def test_the_threshold_sits_between_the_measured_extremes():
    """A pior pergunta COM resposta (K-02) dá 0.694–0.783 conforme a tradução;
    a melhor SEM resposta é o K-06 (Polónia, uma secção vizinha sobre a CSRD) a
    0.418 — cinco sem resposta desde a ADR 356, eram uma só com candidatos (o
    K-03, 0.376). O limiar tem de ficar entre o pior caso de um lado e do outro."""
    assert 0.418 < context_rag.LOW_CONTEXT_THRESHOLD < 0.694


def test_the_condition_records_whether_the_scoring_was_translated():
    with _condicao(RERANK_TRANSLATE="false"):
        assert context_rag.condition()["rerank_translate"] is False
    with _condicao(RERANK_TRANSLATE="true"):
        assert context_rag.condition()["rerank_translate"] is True


@pytest.mark.asyncio
async def test_the_reranker_reads_the_context_and_the_excerpt():
    """ADR 342: o mesmo texto que o estágio 1 embebeu — sem o contexto, o
    excerto que responde ao T-04 ("This weak performance is explained by…")
    não diz de que performance fala."""
    with (
        _condicao(),
        _corpus("c1"),
        patch("src.tools.reranker.score", AsyncMock(return_value=[0.9])) as pontuar,
    ):
        await context_rag.retrieve("why?")

    assert pontuar.await_args.args[1] == ["Capítulo 3\n\nexcerto"]


@pytest.mark.asyncio
async def test_an_excerpt_without_context_is_scored_alone():
    sem = {**_bruto("c1"), "context": ""}
    with (
        _condicao(),
        patch("src.tools.qdrant.search_corpus", AsyncMock(return_value=[sem])),
        patch("src.tools.reranker.score", AsyncMock(return_value=[0.9])) as pontuar,
    ):
        await context_rag.retrieve("why?")

    assert pontuar.await_args.args[1] == ["excerto"]


def _ja_em_ingles():
    # Sem LLM: a deteção de língua sobre palavras-chave soltas não é estável.
    return patch("src.agents.context_rag.in_english", AsyncMock(side_effect=lambda q: q))


def _brutos(*ids: str) -> list[dict]:
    return [_bruto(i) for i in ids]


@pytest.mark.asyncio
async def test_the_question_is_searched_and_scored_once():
    """ADR 351: a pesquisa e o reranker usam a pergunta do turno — uma passagem."""
    with (
        _condicao(),
        _ja_em_ingles(),
        _corpus("c1", "c2") as busca,
        patch("src.tools.reranker.score", AsyncMock(return_value=[0.4, 0.9])) as pontuar,
    ):
        excertos, low_context = await context_rag.retrieve(
            "Why is unemployment so high?", alternative_query="unemployment causes"
        )

    assert busca.await_args.args[0] == "Why is unemployment so high?"
    assert pontuar.await_count == 1
    assert pontuar.await_args.args[0] == "Why is unemployment so high?"
    assert [e.chunk_id for e in excertos] == ["c2", "c1"]
    assert low_context is False


@pytest.mark.asyncio
async def test_below_the_threshold_the_model_query_retries_judged_by_the_question():
    """A consulta do modelo traz candidatos NOVOS, mas quem os julga é a pergunta."""
    pesquisas = AsyncMock(side_effect=[_brutos("c1"), _brutos("c1", "c9")])
    notas = AsyncMock(side_effect=[[0.1], [0.8]])
    with (
        _condicao(),
        _ja_em_ingles(),
        patch("src.tools.qdrant.search_corpus", pesquisas),
        patch("src.tools.reranker.score", notas),
    ):
        excertos, low_context = await context_rag.retrieve(
            "Why so high?", alternative_query="labor market keywords", countries=["ZAF"]
        )

    assert pesquisas.await_args_list[1].args[0] == "labor market keywords"
    # Só o candidato novo é pontuado na segunda vez, e contra a pergunta.
    assert notas.await_args_list[1].args == ("Why so high?", ["Capítulo 3\n\nexcerto"])
    assert [e.chunk_id for e in excertos] == ["c9", "c1"]
    assert low_context is False


@pytest.mark.asyncio
async def test_no_retry_when_the_question_already_passes():
    pesquisas = AsyncMock(return_value=_brutos("c1"))
    with (
        _condicao(),
        _ja_em_ingles(),
        patch("src.tools.qdrant.search_corpus", pesquisas),
        patch("src.tools.reranker.score", AsyncMock(return_value=[0.9])),
    ):
        await context_rag.retrieve("Why?", alternative_query="other words", countries=["ZAF"])

    assert pesquisas.await_count == 1


@pytest.mark.asyncio
async def test_the_retry_finding_nothing_better_stays_low_context():
    with (
        _condicao(),
        _ja_em_ingles(),
        patch(
            "src.tools.qdrant.search_corpus",
            AsyncMock(side_effect=[_brutos("c1"), _brutos("c2")]),
        ),
        patch("src.tools.reranker.score", AsyncMock(side_effect=[[0.1], [0.2]])),
    ):
        _, low_context = await context_rag.retrieve(
            "Why?", alternative_query="kw", countries=["ZAF"]
        )

    assert low_context is True


@pytest.mark.asyncio
async def test_without_a_country_the_model_query_does_not_retry():
    """Sem país a primeira pesquisa já cobriu o corpus inteiro e a síntese; a
    nova tentativa custava ~2 s nas perguntas que acabam em Knowledge Mode."""
    pesquisas = AsyncMock(return_value=_brutos("c1"))
    with (
        _condicao(),
        _ja_em_ingles(),
        patch("src.tools.qdrant.search_corpus", pesquisas),
        patch("src.tools.reranker.score", AsyncMock(return_value=[0.1])) as pontuar,
    ):
        _, low_context = await context_rag.retrieve("Why?", alternative_query="other words")

    # Duas pesquisas do estágio 1 (corpus + documentos de vários países), nenhuma
    # com a consulta do modelo.
    assert pesquisas.await_count == 2
    assert all(c.args[0] != "other words" for c in pesquisas.await_args_list)
    assert pontuar.await_count == 1
    assert low_context is True


def test_stage1_uses_the_official_name_for_another_spelling_of_the_same_country():
    """ADR 355: o relatório escreve "Cabo Verde"; a tradução, "Cape Verde"."""
    texto = context_rag._com_os_nomes_oficiais("Climate risks for Cape Verde?", ["CPV"])
    assert texto == "Climate risks for Cabo Verde?"


def test_stage1_adds_no_country_the_question_does_not_name():
    """Acrescentar "Brazil" a uma pergunta sobre a Amazónia desviava a pesquisa."""
    pergunta = "How is deforestation linked to the economy of the Amazon?"
    assert context_rag._com_os_nomes_oficiais(pergunta, ["BRA"]) == pergunta
    assert context_rag._com_os_nomes_oficiais("Risks for Cabo Verde?", ["CPV"]) == (
        "Risks for Cabo Verde?"
    )


@pytest.mark.asyncio
async def test_without_a_country_the_multi_country_documents_are_searched_apart():
    """ADR 366 (HI-10): sem país, a síntese perdia o top-10 para os relatórios
    de um país. Pesquisada à parte, os seus candidatos chegam ao reranker."""
    pesquisas = AsyncMock(side_effect=[_brutos("pais1", "comum"), _brutos("comum", "sintese")])
    notas = AsyncMock(return_value=[0.2, 0.3, 0.9])
    with (
        _condicao(),
        _ja_em_ingles(),
        patch("src.tools.qdrant.search_corpus", pesquisas),
        patch("src.tools.reranker.score", notas),
    ):
        excertos, low_context = await context_rag.retrieve("Which adaptation measures recur?")

    assert pesquisas.await_args_list[1].kwargs["countries"] == ["multi"]
    assert len(notas.await_args.args[1]) == 3  # sem repetir o excerto comum
    assert excertos[0].chunk_id == "sintese"
    assert low_context is False


@pytest.mark.asyncio
async def test_with_a_country_there_is_no_multi_country_search():
    pesquisas = AsyncMock(return_value=_brutos("c1"))
    with (
        _condicao(),
        _ja_em_ingles(),
        patch("src.tools.qdrant.search_corpus", pesquisas),
        patch("src.tools.reranker.score", AsyncMock(return_value=[0.9])),
    ):
        await context_rag.retrieve("Why?", countries=["ZAF"])

    assert pesquisas.await_count == 1

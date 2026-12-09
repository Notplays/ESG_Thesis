"""O juiz de fundamentação, sem LLM, sem base de dados e sem Qdrant (ADR 370)."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from evals import juiz_fundamentacao as juiz


def _resultado(**extra) -> dict:
    return {
        "id": "HI2-01",
        "regime": "grounded",
        "nao_avaliado": None,
        "trace_ids": ["t1"],
        "recuperados": [[{"chunk_id": "c1"}, {"chunk_id": "c2"}], [{"chunk_id": "c1"}]],
        **extra,
    }


_GROUNDING = {
    "score": 0.35,
    "skipped": False,
    "sentences": [
        {"sentence": "Floods hit Mozambique.", "score": 0.3},
        {"sentence": "In summary:", "score": 0.1},
    ],
}


@pytest.mark.asyncio
async def test_julga_as_frases_gravadas_contra_os_excertos_sem_repetir():
    juiz_falso = AsyncMock(
        return_value=[
            {
                "sentence": "Floods hit Mozambique.",
                "label": "supported",
                "excerpt": 1,
                "reason": "",
            },
            {"sentence": "In summary:", "label": "no_claim", "excerpt": None, "reason": ""},
        ]
    )
    julgadas = await juiz.julgar_corrida(
        [_resultado()],
        ler_grounding=AsyncMock(return_value=_GROUNDING),
        ler_excertos=AsyncMock(return_value={"c1": "text one", "c2": "text two"}),
        juiz=juiz_falso,
    )
    frases, excertos = juiz_falso.await_args.args
    assert frases == ["Floods hit Mozambique.", "In summary:"]
    # c1 aparece em duas pesquisas e entra uma vez só.
    assert excertos == ["text one", "text two"]
    assert julgadas[0]["veredictos"][0]["nota_de_producao"] == 0.3


@pytest.mark.asyncio
async def test_so_respostas_rag_avaliadas_entram():
    ler = AsyncMock(return_value=_GROUNDING)
    julgadas = await juiz.julgar_corrida(
        [_resultado(regime="numeric"), _resultado(nao_avaliado="429")],
        ler_grounding=ler,
        ler_excertos=AsyncMock(),
        juiz=AsyncMock(),
    )
    assert julgadas == []
    ler.assert_not_awaited()


@pytest.mark.asyncio
async def test_uma_frase_sem_veredicto_fica_sem_rotulo():
    """Uma lacuna do juiz não conta como sustentada nem como não sustentada."""
    resposta = juiz.VeredictoResposta(
        verdicts=[juiz.VeredictoFrase(sentence=2, label="supported", excerpt=1)]
    )
    carregado = MagicMock(
        template="{excerpts}\n{sentences}", name="grounding_judge", version="1.0.0"
    )
    with (
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=carregado)),
        patch("src.tools.llm.complete", AsyncMock(return_value=MagicMock(parsed=resposta))),
    ):
        veredictos = await juiz.julgar(["a", "b"], ["x"])
    assert veredictos[0]["label"] is None
    assert veredictos[1]["label"] == "supported"


def test_resumo_tira_no_claim_do_denominador():
    julgadas = [
        {"veredictos": [{"label": "supported"}, {"label": "no_claim"}]},
        {"veredictos": [{"label": "supported"}, {"label": "not_supported"}]},
    ]
    resumo = juiz.resumir(julgadas)
    assert resumo["frases_sustentadas"] == round(2 / 3, 3)
    assert resumo["respostas_totalmente_sustentadas"] == 0.5


def test_kappa_perfeito_e_ao_acaso():
    assert juiz.concordancia(["a", "b", "a"], ["a", "b", "a"]) == 1.0
    assert juiz.concordancia(["a", "a", "b", "b"], ["a", "b", "a", "b"]) == 0.0


def test_a_amostra_nao_mostra_o_rotulo_do_juiz():
    julgadas = [
        {
            "id": "X",
            "veredictos": [{"sentence": f"s{i}", "label": r} for i, r in enumerate(juiz.ROTULOS)],
        }
    ]
    amostra = juiz.amostra_para_rotular(julgadas, n=8)
    assert {"item", "caso", "trace_ids", "frase", "rotulo_humano"} == set(amostra[0])
    assert len(amostra) == len(juiz.ROTULOS)


@pytest.mark.asyncio
async def test_a_amostra_real_so_leva_respostas_com_os_excertos_gravados():
    """ADR 373: o juiz julga amostras de respostas reais, fora do caminho da
    resposta; as anteriores ao ADR não têm `chunk_ids` e ficam de fora."""
    linhas = [
        MagicMock(trace_id="t1", grounding={"chunk_ids": ["c1", "c2"]}),
        MagicMock(trace_id="t2", grounding={"sentences": []}),
        MagicMock(trace_id="t3", grounding={"chunk_ids": ["c9"]}),
    ]
    sessao = MagicMock()
    sessao.scalars = AsyncMock(return_value=MagicMock(all=lambda: linhas))
    contexto = MagicMock(
        __aenter__=AsyncMock(return_value=sessao), __aexit__=AsyncMock(return_value=False)
    )
    with patch.object(juiz, "get_session_factory", return_value=lambda: contexto):
        amostra = await juiz.amostra_de_respostas_reais(5)
    assert [a["id"] for a in amostra] == ["t1", "t3"]
    assert amostra[0]["recuperados"] == [[{"chunk_id": "c1"}, {"chunk_id": "c2"}]]


def _juiz_que_sustenta_tudo():
    """Um LLM falso que sustenta todas as frases que lhe chegam, e conta-as."""
    import re

    chamadas: list[int] = []

    async def complete(prompt, **_):
        n = len(re.findall(r"^\[\d+\] f", prompt, flags=re.M))
        chamadas.append(n)
        return MagicMock(
            parsed=juiz.VeredictoResposta(
                verdicts=[
                    juiz.VeredictoFrase(sentence=i, label="supported", excerpt=1)
                    for i in range(1, n + 1)
                ]
            )
        )

    carregado = MagicMock(
        template="{excerpts}\n{sentences}", name="grounding_judge", version="1.0.0"
    )
    return chamadas, carregado, complete


@pytest.mark.asyncio
async def test_frases_a_mais_sao_julgadas_em_grupos_e_voltam_na_ordem():
    """12 frases em grupos de 5: três chamadas (5, 5, 2), veredictos na ordem."""
    chamadas, carregado, complete = _juiz_que_sustenta_tudo()
    frases = [f"f{i}" for i in range(12)]
    with (
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=carregado)),
        patch("src.tools.llm.complete", side_effect=complete),
    ):
        veredictos = await juiz.julgar(frases, ["x"], por_chamada=5)
    assert sorted(chamadas) == [2, 5, 5]
    assert [v["sentence"] for v in veredictos] == frases
    assert all(v["label"] == "supported" for v in veredictos)


@pytest.mark.asyncio
async def test_zero_por_chamada_e_uma_chamada_so():
    chamadas, carregado, complete = _juiz_que_sustenta_tudo()
    with (
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=carregado)),
        patch("src.tools.llm.complete", side_effect=complete),
    ):
        await juiz.julgar([f"f{i}" for i in range(12)], ["x"], por_chamada=0)
    assert chamadas == [12]


@pytest.mark.asyncio
async def test_um_grupo_que_falha_faz_falhar_o_juiz():
    """Como a chamada única: o `sentence_check` apanha e devolve a resposta intacta."""
    carregado = MagicMock(
        template="{excerpts}\n{sentences}", name="grounding_judge", version="1.0.0"
    )
    with (
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=carregado)),
        patch("src.tools.llm.complete", AsyncMock(side_effect=TimeoutError)),
        pytest.raises(TimeoutError),
    ):
        await juiz.julgar([f"f{i}" for i in range(7)], ["x"], por_chamada=5)

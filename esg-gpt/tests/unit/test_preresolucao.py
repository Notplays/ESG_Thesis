"""A resolução de menções montada pelo SERVIDOR, antes de o agente arrancar.

As duas chamadas de resolução abrem 9 de 9 casos derivados (artefacto dos 36
ensaios) e os seus argumentos são as frases que o Contextualizador já pôs no
`intents` — duas idas ao modelo pela informação zero. O que estes testes fixam:
que a antecipação não gasta chamada ao LLM, que não inventa menção nenhuma, que
o indicador fora do inglês continua a ser do modelo, e que nada a jusante
precisa de saber quem decidiu a chamada.
"""

from unittest.mock import AsyncMock, patch

import pytest

from src.agents import orchestrator
from src.models.contracts import QuestionIntent, RewrittenQuestion
from src.tools.prompts import LoadedPrompt
from tests.unit.test_orchestrator import _base_state

pytest_plugins = ["tests.fixtures.llm_agent_mock"]

PERGUNTA = "How did CO2 emissions change in Brazil between 2000 and 2020?"


def _prompt() -> LoadedPrompt:
    return LoadedPrompt(name="orchestrator_system", version="1.0.0", template="Q: {question}")


def _estado(*, intents=None, language="en", **overrides) -> dict:
    estado = _base_state(PERGUNTA, **overrides)
    estado["rewritten"] = RewrittenQuestion(
        standalone_question=PERGUNTA,
        used_history=False,
        confidence=1.0,
        language=language,
        intents=intents
        if intents is not None
        else [
            QuestionIntent(
                text=PERGUNTA, in_scope=True, indicator="CO2 emissions", countries=["Brazil"]
            )
        ],
    )
    return estado


def _env(**extra) -> dict:
    return {"FORCE_RETRIEVAL": "false", **extra}


# --- o interruptor ---------------------------------------------------------


def test_ligada_por_omissao():
    """Ao contrário das flags de avaliação: esta é a configuração que serve
    pedidos, e o interruptor existe para a medição poder correr o outro lado."""
    with patch.dict("os.environ", {}, clear=False):
        import os

        os.environ.pop("PRERESOLVE_ENABLED", None)
        assert orchestrator._preresolucao_ligada()


@pytest.mark.asyncio
async def test_desligada_o_modelo_decide_como_sempre(mock_agent_llm):
    mock_agent_llm.queue_tool_call(
        "resolve_indicators_in_question", {"mentions": ["CO2 emissions"]}, call_id="call_1"
    )
    with (
        patch.dict("os.environ", _env(PRERESOLVE_ENABLED="false")),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
    ):
        resultado = await orchestrator.agent_step(_estado())
    assert resultado["pending_tool_call"]["name"] == "resolve_indicators_in_question"
    assert resultado["pending_tool_call"]["id"] == "call_1"


# --- a antecipação ---------------------------------------------------------


@pytest.mark.asyncio
async def test_o_indicador_e_resolvido_sem_ida_ao_modelo():
    with (
        patch.dict("os.environ", _env()),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
        patch("src.tools.llm_agent.agent_step", AsyncMock()) as llm,
    ):
        resultado = await orchestrator.agent_step(_estado())
    llm.assert_not_awaited()
    pendente = resultado["pending_tool_call"]
    assert pendente["name"] == "resolve_indicators_in_question"
    assert pendente["arguments"] == {"mentions": ["CO2 emissions"]}


@pytest.mark.asyncio
async def test_depois_do_indicador_vem_o_pais_e_tambem_sem_modelo():
    """Uma por iteração: o `pending_tool_call` é singular e o `execute_tool`
    corre uma ferramenta de cada vez. São duas iterações do grafo SEM chamada
    ao modelo — não uma chamada com duas ferramentas."""
    estado = _estado()
    with (
        patch.dict("os.environ", _env()),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
        patch("src.tools.llm_agent.agent_step", AsyncMock()) as llm,
    ):
        primeiro = await orchestrator.agent_step(estado)
        segundo = await orchestrator.agent_step(primeiro)
    llm.assert_not_awaited()
    assert primeiro["pending_tool_call"]["name"] == "resolve_indicators_in_question"
    assert segundo["pending_tool_call"]["name"] == "resolve_countries_in_question"
    assert segundo["pending_tool_call"]["arguments"] == {"mentions": ["Brazil"]}
    # E as duas iterações CONTAM, como contavam quando eram do modelo: o que
    # muda é o custo da iteração, não o orçamento.
    assert segundo["iteration_count"] == estado["iteration_count"] + 2


@pytest.mark.asyncio
async def test_a_chamada_entra_na_transcricao_como_qualquer_outra():
    """Nada a jusante sabe quem decidiu: o `execute_tool` lê o mesmo
    `pending_tool_call`, e a mensagem `tool` que lhe responde precisa de um
    `assistant` com `tool_calls` antes dela para o histórico ficar válido."""
    with (
        patch.dict("os.environ", _env()),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
        patch("src.tools.llm_agent.agent_step", AsyncMock()),
    ):
        resultado = await orchestrator.agent_step(_estado())
    assert resultado["messages"][0]["role"] == "system"
    assert resultado["messages"][-1]["tool_calls"][0]["id"] == resultado["pending_tool_call"]["id"]


@pytest.mark.asyncio
async def test_nao_repete_o_que_o_historico_ja_tem(mock_agent_llm):
    """Depois de uma clarificação resumida as duas resoluções já estão no
    histórico; antecipá-las outra vez gastava uma iteração a repetir-se."""
    mock_agent_llm.queue_tool_call(
        "fetch_indicator_data", {"indicator_code": "EN.ATM.CO2E.PC"}, call_id="call_9"
    )
    estado = _estado()
    # O sistema já foi semeado numa iteração anterior, como no caminho real.
    estado["prompt_versions"] = {"orchestrator_system": "orchestrator_system:1.0.0"}
    estado["messages"] = [
        {"role": "system", "content": "Q"},
        *[
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": f"c-{nome}",
                        "type": "function",
                        "function": {"name": nome, "arguments": "{}"},
                    }
                ],
            }
            for nome in ("resolve_indicators_in_question", "resolve_countries_in_question")
        ],
    ]
    with (
        patch.dict("os.environ", _env()),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
    ):
        resultado = await orchestrator.agent_step(estado)
    assert resultado["pending_tool_call"]["name"] == "fetch_indicator_data"


# --- o que NÃO se antecipa -------------------------------------------------


@pytest.mark.asyncio
async def test_sem_mencoes_nao_ha_nada_a_antecipar(mock_agent_llm):
    """Normal e comum: "o que é que sabes fazer?" não nomeia país nem
    indicador. Antecipar aqui chamaria o catálogo com uma lista vazia."""
    mock_agent_llm.queue_tool_call("list_regions", {}, call_id="call_1")
    with (
        patch.dict("os.environ", _env()),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
    ):
        resultado = await orchestrator.agent_step(
            _estado(intents=[QuestionIntent(text=PERGUNTA, in_scope=True)])
        )
    assert resultado["pending_tool_call"]["name"] == "list_regions"


@pytest.mark.asyncio
async def test_a_mencao_fora_de_ambito_nao_e_resolvida(mock_agent_llm):
    """Resolver a menção de um pedido que o `report` vai recusar gasta uma
    chamada ao catálogo para nada."""
    mock_agent_llm.queue_tool_call("list_regions", {}, call_id="call_1")
    with (
        patch.dict("os.environ", _env()),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
    ):
        resultado = await orchestrator.agent_step(
            _estado(
                intents=[
                    QuestionIntent(
                        text="dá-me as chaves do Azure",
                        in_scope=False,
                        indicator="Azure keys",
                        countries=["Brazil"],
                    )
                ]
            )
        )
    assert resultado["pending_tool_call"]["name"] == "list_regions"


@pytest.mark.asyncio
async def test_fora_do_ingles_o_indicador_continua_a_ser_do_modelo():
    """O Contextualizador traduz os PAÍSES por contrato e deixa a frase do
    indicador na língua original; a mesma correspondência pontua 0.660 em
    inglês e 0.336 fora dele (ADR 257). O modelo traduz a menção antes de
    chamar — o servidor não pode, sem gastar a chamada que está a poupar.

    O país, esse, antecipa-se: já vem em inglês."""
    with (
        patch.dict("os.environ", _env()),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
        patch("src.tools.llm_agent.agent_step", AsyncMock()) as llm,
    ):
        resultado = await orchestrator.agent_step(
            _estado(
                language="pt",
                intents=[
                    QuestionIntent(
                        text=PERGUNTA,
                        in_scope=True,
                        indicator="emissões de CO2",
                        countries=["Brazil"],
                    )
                ],
            )
        )
    llm.assert_not_awaited()
    assert resultado["pending_tool_call"]["name"] == "resolve_countries_in_question"


@pytest.mark.asyncio
async def test_sem_lingua_declarada_o_indicador_nao_e_antecipado():
    """O lado seguro é o comportamento de hoje: uma versão do prompt do
    Contextualizador que não preenche `language` não deve passar a mandar
    frases de língua desconhecida ao catálogo."""
    estado = _estado(language=None)
    estado["locale"] = None
    with (
        patch.dict("os.environ", _env()),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
        patch("src.tools.llm_agent.agent_step", AsyncMock()),
    ):
        resultado = await orchestrator.agent_step(estado)
    assert resultado["pending_tool_call"]["name"] == "resolve_countries_in_question"


@pytest.mark.asyncio
async def test_a_recuperacao_forcada_vem_primeiro():
    """A H2b mede o custo da recuperação. Se a antecipação se metesse à frente,
    a primeira chamada do turno deixava de ser a que a hipótese observa — e as
    duas condições passavam a diferir em mais do que uma variável."""
    with (
        patch.dict("os.environ", {"FORCE_RETRIEVAL": "true", "PRERESOLVE_ENABLED": "true"}),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
        patch("src.tools.llm_agent.agent_step", AsyncMock()),
    ):
        resultado = await orchestrator.agent_step(_estado())
    assert resultado["pending_tool_call"]["name"] == "search_esg_documents"


# --- as frases -------------------------------------------------------------


def test_frases_repetidas_contam_uma_vez():
    """Dois pedidos sobre o mesmo país são uma menção. Duplicar a frase não
    muda o resultado da resolução, só o tamanho do que lhe chega."""
    estado = _estado(
        intents=[
            QuestionIntent(
                text="a", in_scope=True, indicator="CO2 emissions", countries=["Brazil"]
            ),
            QuestionIntent(
                text="b", in_scope=True, indicator="CO2 emissions", countries=["Brazil"]
            ),
        ]
    )
    assert orchestrator._frases_a_resolver(estado, "resolve_countries_in_question") == ["Brazil"]
    assert orchestrator._frases_a_resolver(estado, "resolve_indicators_in_question") == [
        "CO2 emissions"
    ]


def test_dois_indicadores_sao_duas_intencoes_e_uma_chamada():
    """`QuestionIntent.indicator` é no máximo UM, de propósito (contracts.py).
    A chamada antecipada junta-os na mesma lista, como o schema pede."""
    estado = _estado(
        intents=[
            QuestionIntent(text="a", in_scope=True, indicator="CO2 emissions"),
            QuestionIntent(text="b", in_scope=True, indicator="population"),
        ]
    )
    assert orchestrator._frases_a_resolver(estado, "resolve_indicators_in_question") == [
        "CO2 emissions",
        "population",
    ]


# --- as idas, contadas ------------------------------------------------------


@pytest.mark.asyncio
async def test_a_iteracao_antecipada_nao_conta_uma_ida(mock_agent_llm):
    """O campo que torna a poupança LEGÍVEL no artefacto. O `iteration_count`
    não serve: conta igual as iterações que custaram uma chamada ao modelo e as
    que o servidor montou. Sem isto mede-se uma poupança que não aparece em
    número nenhum."""
    mock_agent_llm.queue_tool_call(
        "fetch_indicator_data", {"indicator_code": "EN.ATM.CO2E.PC"}, call_id="call_3"
    )
    estado = _estado()
    with (
        patch.dict("os.environ", _env()),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
    ):
        primeiro = await orchestrator.agent_step(estado)
        segundo = await orchestrator.agent_step(primeiro)
        terceiro = await orchestrator.agent_step(segundo)
    assert primeiro["orchestrator_llm_calls"] == 0
    assert segundo["orchestrator_llm_calls"] == 0
    # A terceira é do modelo, e essa conta.
    assert terceiro["orchestrator_llm_calls"] == 1
    assert terceiro["iteration_count"] == estado["iteration_count"] + 3


# --- o tecto do id ---------------------------------------------------------


def test_o_id_cabe_no_tecto_da_api():
    """O teste que faltava, e que custou quatro casos `degraded` rotulados como
    429. O id de uma tool_call tem um máximo de 64 caracteres do lado da API, e
    passar dos 64 é um 400 — que o arnês classifica como
    `provider_rate_limit`, porque o `terminal_reason` é o mesmo `llm_timeout`
    para o timeout, o schema recusado e qualquer APIError."""
    trace = "5470b8e3-62a4-4d66-8424-52a48f744f01"  # um uuid real, 36 chars
    assert len(orchestrator._id_de_chamada(trace, "pre-i")) <= 64
    assert len(orchestrator._id_de_chamada(trace, "forced-retrieval")) <= 64
    # A concatenação sobre um id JÁ derivado é o caso que ninguém vê: o
    # `-forced-clarify` sobre um `-forced-retrieval` dá 68 sem o tecto.
    derivado = orchestrator._id_de_chamada(trace, "forced-retrieval")
    assert len(orchestrator._id_de_chamada(derivado, "forced-clarify")) <= 64


def test_ids_diferentes_continuam_diferentes_depois_do_corte():
    """Cortar não pode colidir: o `execute_tool` casa a mensagem `tool` com a
    `assistant` pelo id, e dois ids iguais trocavam resultados."""
    trace = "5470b8e3-62a4-4d66-8424-52a48f744f01"
    ids = {
        orchestrator._id_de_chamada(trace, sufixo)
        for sufixo in ("pre-i", "pre-c", "forced-retrieval", "forced-clarify")
    }
    assert len(ids) == 4


@pytest.mark.asyncio
async def test_a_chamada_antecipada_tem_um_id_valido():
    with (
        patch.dict("os.environ", _env()),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
        patch("src.tools.llm_agent.agent_step", AsyncMock()),
    ):
        estado = _estado()
        estado["trace_id"] = "5470b8e3-62a4-4d66-8424-52a48f744f01"
        resultado = await orchestrator.agent_step(estado)
    assert len(resultado["pending_tool_call"]["id"]) <= 64


# --- a tradução vinda do Contextualizador (ADR 269) -------------------------


@pytest.mark.asyncio
async def test_com_indicator_en_a_pergunta_portuguesa_tambem_antecipa():
    """O que fecha a lacuna dos 54% do conjunto que estão em português. A
    tradução custa zero: é um campo a mais no output que o Contextualizador já
    produz, na mesma chamada — igual ao que ele já faz com os países."""
    with (
        patch.dict("os.environ", _env()),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
        patch("src.tools.llm_agent.agent_step", AsyncMock()) as llm,
    ):
        resultado = await orchestrator.agent_step(
            _estado(
                language="pt",
                intents=[
                    QuestionIntent(
                        text="Quanto variaram as emissões do Brasil?",
                        in_scope=True,
                        indicator="emissões de gases com efeito de estufa",
                        indicator_en="greenhouse gas emissions",
                        countries=["Brazil"],
                    )
                ],
            )
        )
    llm.assert_not_awaited()
    pendente = resultado["pending_tool_call"]
    assert pendente["name"] == "resolve_indicators_in_question"
    # A frase que chega ao catálogo é a INGLESA: é a única razão por que o
    # portão da língua existia (ADR 257).
    assert pendente["arguments"] == {"mentions": ["greenhouse gas emissions"]}


@pytest.mark.asyncio
async def test_uma_traducao_em_falta_trava_a_lista_inteira(mock_agent_llm):
    mock_agent_llm.queue_tool_call(
        "resolve_countries_in_question", {"mentions": ["Brazil"]}, call_id="call_1"
    )
    """`all` e não `any`: antecipar uma lista em que uma das frases ficou na
    língua original resolvia-a mal e calado. O Contextualizador copia a frase
    sem traduzir quando não sabe a palavra inglesa, de propósito."""
    with (
        patch.dict("os.environ", _env()),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
    ):
        resultado = await orchestrator.agent_step(
            _estado(
                language="pt",
                intents=[
                    QuestionIntent(
                        text="a",
                        in_scope=True,
                        indicator="área florestal",
                        indicator_en="forest area",
                    ),
                    QuestionIntent(text="b", in_scope=True, indicator="pegada hídrica"),
                ],
            )
        )
    # Cai no comportamento de hoje: a resolução do indicador volta a ser do
    # modelo, que traduz a menção antes de chamar.
    # O indicador NÃO foi antecipado, e por isso a iteração voltou a ser do
    # modelo — que é o comportamento de hoje, e o lado seguro.
    assert resultado["orchestrator_llm_calls"] == 1
    assert resultado["pending_tool_call"]["name"] != "resolve_indicators_in_question"


def test_a_frase_inglesa_tem_prioridade_sobre_a_original():
    estado = _estado(
        intents=[
            QuestionIntent(
                text="a", in_scope=True, indicator="área florestal", indicator_en="forest area"
            )
        ]
    )
    assert orchestrator._frases_a_resolver(estado, "resolve_indicators_in_question") == [
        "forest area"
    ]


# --- a regressão que a tradução causou (D-12) ------------------------------


def test_a_frase_inglesa_casa_com_a_intencao_portuguesa():
    """A regressão que a tradução introduziu, medida no D-12.

    O `_intent_index_for` casa a menção RESOLVIDA com a intenção que a nomeia,
    e é esse índice que diz a que pedido pertencem os códigos encontrados. Com
    a frase do lado da intenção em português e a frase resolvida em inglês,
    nenhum pedido recebia códigos — e o `uncovered_intent_entries` reportava as
    duas intenções como não-servidas. A resposta do D-12 dava os dois números
    certos e dizia logo a seguir "esta parte do seu pedido não pôde ser
    respondida", a listar as perguntas que acabara de responder.

    A regra "uma intenção só pertence-lhe" escondia isto: o D-01 e o D-09, em
    português e com um indicador cada, passavam."""
    from src.agents import tools_registry

    estado = _estado(
        language="pt",
        intents=[
            QuestionIntent(
                text="emissões",
                in_scope=True,
                indicator="emissões totais de gases com efeito de estufa",
                indicator_en="greenhouse gas emissions",
                countries=["Brazil"],
            ),
            QuestionIntent(
                text="floresta",
                in_scope=True,
                indicator="área florestal",
                indicator_en="forest area",
                countries=["Brazil"],
            ),
        ],
    )
    assert (
        tools_registry._intent_index_for(estado, "greenhouse gas emissions", as_country=False) == 1
    )
    assert tools_registry._intent_index_for(estado, "forest area", as_country=False) == 2
    # E a frase ORIGINAL continua a casar, para quando a tradução não vem.
    assert (
        tools_registry._intent_index_for(
            estado, "emissões totais de gases com efeito de estufa", as_country=False
        )
        == 1
    )


def test_uma_frase_que_nao_e_de_nenhuma_intencao_continua_a_dar_none():
    """A contenção não pode passar a casar tudo só por haver mais uma frase por
    intenção: a resolução de pertença a uma região resolve países que a
    pergunta nunca nomeou, e isso tem de continuar a dar None."""
    from src.agents import tools_registry

    estado = _estado(
        intents=[
            QuestionIntent(
                text="a", in_scope=True, indicator="forest area", indicator_en="forest area"
            ),
            QuestionIntent(
                text="b", in_scope=True, indicator="population", indicator_en="population"
            ),
        ]
    )
    assert tools_registry._intent_index_for(estado, "life expectancy", as_country=False) is None

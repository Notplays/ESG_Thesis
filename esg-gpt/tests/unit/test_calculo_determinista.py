"""A conta de uma pergunta derivada, montada pelo SERVIDOR.

Medido nos 11 casos derivados: o `run_analysis` é 57,5% da latência do turno
(306 s de 532 s) porque gera o código com uma chamada ao LLM (ADR 111). E a
biblioteca de operações reproduz a conta de 6 desses 11 — a maioria das
perguntas derivadas é UM país, dois anos, uma operação.

A ADR 277 tentou isto só para comparações MULTI-PAÍS, que são 1 em 11, e foi
revertida. O que mudou é o âmbito, não o mecanismo.

Medido ao vivo depois desta mudança: D-01 de 53,9 s para 22,2 s, D-11 de 68,2 s
para 26,9 s, D-12 de 133,4 s para 24,7 s — os três `verified` e a passar.

O que estes testes fixam é sobretudo o que NÃO se faz: o encaminhamento tem de
cair no `run_analysis` em tudo o que o servidor não consiga afirmar, porque uma
conta sobre a janela errada é pior do que uma conta lenta.
"""

from unittest.mock import AsyncMock, patch

import pytest

from src.agents import orchestrator, tools_registry
from src.models.contracts import QuestionIntent, RewrittenQuestion
from src.tools import operations
from src.tools.prompts import LoadedPrompt
from tests.unit.test_orchestrator import _base_state

pytest_plugins = ["tests.fixtures.llm_agent_mock"]

PERGUNTA = "Quanto variaram, em percentagem, as emissões do Brasil entre 2010 e 2022?"

_FETCH = {
    "tool_call_id": "call_fetch",
    "bundles": [
        {
            "country_code": "BRA",
            "indicator_code": "EN.GHG.ALL.MT.CE.AR5",
            "values": {"2010": 1110.0271, "2022": 1278.5422},
        }
    ],
}


def _prompt() -> LoadedPrompt:
    return LoadedPrompt(name="orchestrator_system", version="1.0.0", template="Q: {question}")


def _estado(
    *,
    pergunta=PERGUNTA,
    operacao="percent_change",
    de="2010",
    ate="2022",
    ultimos=None,
    paises=("Brazil",),
    fetch=_FETCH,
    **overrides,
) -> dict:
    estado = _base_state(pergunta, **overrides)
    estado["rewritten"] = RewrittenQuestion(
        standalone_question=pergunta,
        used_history=False,
        confidence=1.0,
        language="pt",
        intents=[
            QuestionIntent(
                text=pergunta,
                in_scope=True,
                indicator="emissões",
                indicator_en="greenhouse gas emissions",
                countries=list(paises),
                operation=operacao,
                year_from=de,
                year_to=ate,
                last_n_years=ultimos,
            )
        ],
    )
    estado["tool_call_results"] = {"call_fetch": fetch} if fetch else {}
    estado["prompt_versions"] = {"orchestrator_system": "orchestrator_system:1.0.0"}
    # As resoluções já aconteceram: no fluxo real vêm ANTES do fetch, e sem elas
    # no histórico a antecipação do ADR 269 fica à frente desta.
    estado["messages"] = [
        {"role": "system", "content": "Q"},
        *(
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
        ),
    ]
    return estado


# A operação que a maioria dos testes usa; a janela precisa de saber a aridade.
_OP = operations.OPERACOES["percent_change"]


def _env(**extra) -> dict:
    return {"FORCE_RETRIEVAL": "false", **extra}


def _compute_feito(indicador: str, pais: str) -> dict:
    """Uma chamada de cálculo já no histórico, como o `execute_tool` a deixa."""
    import json

    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": "c-done",
                "type": "function",
                "function": {
                    "name": "compute",
                    "arguments": json.dumps(
                        {
                            "operation": "percent_change",
                            "inputs": [
                                {"country_code": pais, "indicator_code": indicador, "year": "2010"},
                                {"country_code": pais, "indicator_code": indicador, "year": "2022"},
                            ],
                        }
                    ),
                },
            }
        ],
    }


# --- a chamada que o servidor monta ---------------------------------------


def test_o_servidor_monta_a_conta_e_nao_gera_codigo():
    forcada = orchestrator._calculo_determinista(_estado())
    assert forcada["name"] == "compute"
    assert forcada["arguments"]["operation"] == "percent_change"
    entradas = forcada["arguments"]["inputs"]
    assert [e["year"] for e in entradas] == ["2010", "2022"]
    assert all(e["country_code"] == "BRA" for e in entradas)
    # A morada aponta para o resultado do FETCH, não para uma análise.
    assert all(e["source_tool_call_id"] == "call_fetch" for e in entradas)


@pytest.mark.asyncio
async def test_nao_gasta_uma_ida_ao_modelo():
    with (
        patch.dict("os.environ", _env()),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
        patch("src.tools.llm_agent.agent_step", AsyncMock()) as llm,
    ):
        resultado = await orchestrator.agent_step(_estado())
    llm.assert_not_awaited()
    assert resultado["pending_tool_call"]["name"] == "compute"
    assert resultado["orchestrator_llm_calls"] == 0


def test_o_id_cabe_no_tecto_da_api():
    estado = _estado()
    estado["trace_id"] = "5470b8e3-62a4-4d66-8424-52a48f744f01"
    assert len(orchestrator._calculo_determinista(estado)["id"]) <= 64


# --- várias contas no mesmo turno -----------------------------------------


def test_dois_paises_dao_duas_contas_uma_por_iteracao():
    """O D-11 quer a variação de DOIS países e os dois números. O
    `pending_tool_call` é singular, logo é uma conta por iteração."""
    fetch = {
        **_FETCH,
        "bundles": [
            *_FETCH["bundles"],
            {
                "country_code": "POL",
                "indicator_code": "EN.GHG.ALL.MT.CE.AR5",
                "values": {"2010": 400.0, "2022": 371.8},
            },
        ],
    }
    estado = _estado(paises=("Brazil", "Poland"), fetch=fetch)
    calculos = orchestrator._calculos_da_pergunta(estado, _OP)
    # Dois anos E dois países: o eixo é o TEMPO, logo uma conta POR país.
    assert orchestrator._eixo_da_comparacao(["BRA", "POL"], ["2010", "2022"]) == "anos"
    assert sorted(c["chave"][1] for c in calculos) == ["BRA", "POL"]
    # A primeira sai; com ela no histórico, sai a segunda.
    primeira = orchestrator._calculo_determinista(estado)
    pais_1 = primeira["arguments"]["inputs"][0]["country_code"]
    assert len(primeira["arguments"]["inputs"]) == 2  # os dois ANOS daquele país
    estado["messages"] = [
        *estado["messages"],
        _compute_feito("EN.GHG.ALL.MT.CE.AR5", pais_1),
    ]
    segunda = orchestrator._calculo_determinista(estado)
    assert segunda["arguments"]["inputs"][0]["country_code"] != pais_1


def test_dois_indicadores_dao_duas_contas():
    """O D-12: o mesmo país, dois indicadores, dois fetches."""
    estado = _estado()
    estado["tool_call_results"] = {
        "call_fetch": _FETCH,
        "call_fetch_2": {
            "tool_call_id": "call_fetch_2",
            "bundles": [
                {
                    "country_code": "BRA",
                    "indicator_code": "AG.LND.FRST.ZS",
                    "values": {"2010": 61.0, "2022": 57.6},
                }
            ],
        },
    }
    calculos = orchestrator._calculos_da_pergunta(estado, _OP)
    assert sorted(c["chave"][0] for c in calculos) == [
        "AG.LND.FRST.ZS",
        "EN.GHG.ALL.MT.CE.AR5",
    ]


def test_sem_sandbox_o_servidor_tambem_nao_calcula(monkeypatch):
    """A condição da H1b é cálculo EXECUTADO contra cálculo de cabeça. Medido no
    smoke do HD-01 (ADR 383): com o `run_analysis` fora, o servidor montava o
    `compute` na mesma e o modelo copiava o resultado."""
    monkeypatch.setenv("SANDBOX_ENABLED", "false")
    assert orchestrator._calculo_determinista(_estado()) is None
    monkeypatch.setenv("SANDBOX_ENABLED", "true")
    assert orchestrator._calculo_determinista(_estado()) is not None


def test_uma_conta_ja_feita_nao_se_repete():
    estado = _estado()
    estado["messages"] = [*estado["messages"], _compute_feito("EN.GHG.ALL.MT.CE.AR5", "BRA")]
    assert orchestrator._calculo_determinista(estado) is None


# --- o encaminhamento: tudo o que cai no run_analysis ---------------------


def test_sem_operacao_declarada_nao_se_aplica():
    """O servidor não adivinha a unidade: "quanto variou" em toneladas e em
    percentagem são respostas diferentes (ADR 276)."""
    assert orchestrator._calculo_determinista(_estado(operacao=None)) is None


def test_uma_operacao_que_a_biblioteca_nao_tem_nao_se_aplica():
    """O D-09 pede "por milhão de dólares de PIB" — uma escala que não é
    operação. O Contextualizador deixa `operation` vazio e isto nem arranca."""
    assert orchestrator._calculo_determinista(_estado(operacao="per_million")) is None


def test_sem_JANELA_declarada_nao_se_aplica():
    """A janela é a ÚNICA fonte dos anos (ADR 285). Até aqui havia um atalho
    meu: uma regex lia os anos do TEXTO da pergunta, e isso é adivinhar.

    Medido no D-08: a pergunta diz "normalise to their 2000 level", a regex leu
    UM ano, e `1 ano + 2 países` deu o eixo dos PAÍSES — o servidor comparou o
    valor da Etiópia em 2000 com o do Vietname em 2000 e produziu um número que
    não responde a nada. O modelo citou-o. O 2000 ali é a BASE, e quem sabe a
    diferença é quem lê a pergunta."""
    estado = _estado(de=None, ate=None)
    assert orchestrator._janela_da_pergunta(estado) is None
    assert orchestrator._calculo_determinista(estado) is None


def test_um_ano_pedido_sem_valor_nao_se_aplica():
    """A conta não se faz com um buraco, e trocar o ano era o servidor a mudar
    a pergunta."""
    fetch = {**_FETCH, "bundles": [{**_FETCH["bundles"][0], "values": {"2010": 1110.0}}]}
    assert orchestrator._calculo_determinista(_estado(fetch=fetch)) is None


def test_a_aridade_da_operacao_escolhe_os_EXTREMOS_da_janela():
    """`percent_change` quer exactamente dois, e a janela pode trazer mais anos:
    leva os dois EXTREMOS, não dois quaisquer. É a biblioteca a decidir
    (`maximo == 2`), não um juízo aqui (ADR 280)."""
    serie = {str(ano): float(ano) for ano in range(2010, 2023)}
    fetch = {**_FETCH, "bundles": [{**_FETCH["bundles"][0], "values": serie}]}
    forcada = orchestrator._calculo_determinista(_estado(fetch=fetch))
    assert [e["year"] for e in forcada["arguments"]["inputs"]] == ["2010", "2022"]


def test_sem_dados_nenhuns_nao_se_aplica():
    """Antes do fetch não há o que calcular: isto aplica-se depois, quando os
    dados chegarem."""
    assert orchestrator._calculo_determinista(_estado(fetch=None)) is None


def test_um_fetch_com_erro_nao_conta():
    assert (
        orchestrator._calculo_determinista(
            _estado(fetch={"error": "api_timeout", "message": "..."})
        )
        is None
    )


def test_um_pais_que_a_pergunta_nao_nomeia_nao_entra():
    """A resolução de pertença a uma região traz países que a pergunta nunca
    nomeou; calcular para eles respondia a outra pergunta."""
    fetch = {
        **_FETCH,
        "bundles": [
            {
                "country_code": "POL",
                "indicator_code": "EN.GHG.ALL.MT.CE.AR5",
                "values": {"2010": 400.0, "2022": 371.8},
            }
        ],
    }
    assert orchestrator._calculos_da_pergunta(_estado(fetch=fetch), _OP) == []


def test_nao_se_aplica_depois_de_uma_analise_do_modelo():
    """Se ele já escreveu o código, o resultado é dele: refazer a conta aqui
    duplicava-a e dava duas moradas para o mesmo número."""
    estado = _estado()
    estado["messages"] = [
        *estado["messages"],
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "run_analysis", "arguments": "{}"},
                }
            ],
        },
    ]
    assert orchestrator._calculo_determinista(estado) is None


def test_o_interruptor_desliga_tudo():
    with patch.dict("os.environ", {"PRERESOLVE_ENABLED": "false"}):
        assert orchestrator._calculo_determinista(_estado()) is None


# --- a ordem entre as chamadas forçadas -----------------------------------


@pytest.mark.asyncio
async def test_a_recuperacao_forcada_continua_a_vir_primeiro():
    """A H2a mede o custo da recuperação, e a sua primeira chamada tem de
    continuar a ser a que a hipótese observa."""
    with (
        patch.dict("os.environ", {"FORCE_RETRIEVAL": "true", "PRERESOLVE_ENABLED": "true"}),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
        patch("src.tools.llm_agent.agent_step", AsyncMock()),
    ):
        resultado = await orchestrator.agent_step(_estado())
    assert resultado["pending_tool_call"]["name"] == "search_esg_documents"


# --- o cálculo do servidor é reconhecido como cálculo ---------------------


def test_o_resultado_do_compute_conta_como_calculo():
    """O bloqueio que reverteu a ADR 277: o `calculation_retry` reconhecia um
    cálculo pela presença de `output`, e o `compute` de uma SELECÇÃO devolve
    `values` sem `output` de topo, de propósito (ADR 267). A defesa está certa —
    existe para o modelo não dizer "calculei" sobre um número que inventou — e o
    que lhe faltava era saber que há duas assinaturas de cálculo."""
    assert orchestrator._e_um_calculo({"output": 15.18})
    assert orchestrator._e_um_calculo({"values": {"ZAF": 7910.0}, "winner": "ZAF"})
    assert not orchestrator._e_um_calculo({"output": 1.0, "error": "invalid_operation"})
    assert not orchestrator._e_um_calculo({"bundles": []})
    assert not orchestrator._e_um_calculo("não é um dicionário")


# --- o EIXO: duas dimensões, não uma --------------------------------------


def test_a_matriz_do_eixo():
    """Duas dimensões, e a conta é uma matriz pequena:

    |                | um ano                   | vários anos        |
    |----------------|--------------------------|--------------------|
    | um país        | nada a calcular          | variação no tempo  |
    | vários países  | diferença entre países   | uma conta POR país |
    """
    assert orchestrator._eixo_da_comparacao(["BRA"], ["2010", "2022"]) == "anos"
    assert orchestrator._eixo_da_comparacao(["ZAF", "POL"], ["2020"]) == "paises"
    assert orchestrator._eixo_da_comparacao(["BRA", "POL"], ["2010", "2022"]) == "anos"
    # Um país e um ano é um VALOR, não uma conta.
    assert orchestrator._eixo_da_comparacao(["BRA"], ["2020"]) is None
    assert orchestrator._eixo_da_comparacao(["BRA"], []) is None


def test_o_eixo_dos_paises_da_uma_conta_com_um_input_por_pais():
    """O D-06: "quantos pontos separam a África do Sul da Polónia" — dois
    países, um ano. É o caso do ADR 259, e o meu enumerador só variava os anos."""
    fetch = {
        "tool_call_id": "call_fetch",
        "bundles": [
            {
                "country_code": pais,
                "indicator_code": "EG.ELC.COAL.ZS",
                "values": {"2020": valor},
            }
            for pais, valor in (("ZAF", 85.0), ("POL", 70.0))
        ],
    }
    estado = _estado(
        pergunta="¿Cuántos puntos porcentuales separan a Sudáfrica de Polonia en 2020?",
        operacao="difference",
        paises=("South Africa", "Poland"),
        fetch=fetch,
        de="2020",
        ate="2020",
    )
    calculos = orchestrator._calculos_da_pergunta(estado, _OP)
    assert len(calculos) == 1
    entradas = calculos[0]["inputs"]
    assert [e["country_code"] for e in entradas] == ["ZAF", "POL"]
    assert all(e["year"] == "2020" for e in entradas)
    forcada = orchestrator._calculo_determinista(estado)
    assert forcada["arguments"]["operation"] == "difference"


def test_a_ORDEM_dos_paises_e_a_da_pergunta():
    """`difference` é `a - b`: "quantos pontos separam A de B" é A menos B, e a
    ordem é a da pergunta. Herdar outra ordem invertia o sinal."""
    fetch = {
        "tool_call_id": "call_fetch",
        "bundles": [
            {"country_code": p, "indicator_code": "EG.ELC.COAL.ZS", "values": {"2020": v}}
            for p, v in (("POL", 70.0), ("ZAF", 85.0))  # o fetch devolve ao contrário
        ],
    }
    estado = _estado(
        pergunta="¿Cuántos puntos separan a Sudáfrica de Polonia en 2020?",
        operacao="difference",
        paises=("South Africa", "Poland"),
        fetch=fetch,
        de="2020",
        ate="2020",
    )
    entradas = orchestrator._calculos_da_pergunta(estado, _OP)[0]["inputs"]
    assert [e["country_code"] for e in entradas] == ["ZAF", "POL"]


def test_um_pais_da_pergunta_sem_valor_naquele_ano_nao_se_aplica():
    """Comparar os que sobraram respondia a uma pergunta diferente."""
    fetch = {
        "tool_call_id": "call_fetch",
        "bundles": [
            {"country_code": "ZAF", "indicator_code": "EG.ELC.COAL.ZS", "values": {"2020": 85.0}},
            {"country_code": "POL", "indicator_code": "EG.ELC.COAL.ZS", "values": {"2019": 70.0}},
        ],
    }
    estado = _estado(
        pergunta="¿Cuántos puntos separan a Sudáfrica de Polonia en 2020?",
        operacao="difference",
        paises=("South Africa", "Poland"),
        fetch=fetch,
        de=None,
        ate=None,
    )
    assert orchestrator._calculos_da_pergunta(estado, _OP) == []


def test_a_chave_e_a_mesma_funcao_dos_dois_lados():
    """Duas formas de construir a chave divergiriam no caso que importa: com o
    eixo nos países, uma conta tem vários países, e uma chave por país fazia o
    servidor repeti-la uma vez por cada um."""
    entradas = [
        {"indicator_code": "X", "country_code": "ZAF", "year": "2020"},
        {"indicator_code": "X", "country_code": "POL", "year": "2020"},
    ]
    assert orchestrator._chave_do_calculo(entradas) == ("X", "POL+ZAF")
    # E a mesma chave sai do histórico, pela MESMA função.
    import json

    estado = _estado()
    estado["messages"] = [
        *estado["messages"],
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "c-done",
                    "type": "function",
                    "function": {
                        "name": "compute",
                        "arguments": json.dumps({"operation": "difference", "inputs": entradas}),
                    },
                }
            ],
        },
    ]
    assert orchestrator._computes_ja_pedidos(estado) == {("X", "POL+ZAF")}


# --- a JANELA, quando a pergunta não escreve os anos (ADR 280) -------------

_SERIE = {str(ano): float(ano) for ano in range(2005, 2023)}


def _com_janela(*, de=None, ate=None, ultimos=None, operacao="percent_change", pergunta=None):
    estado = _estado(
        pergunta=pergunta or "De quanto foi o crescimento do consumo de Cabo Verde?",
        operacao=operacao,
        paises=("Cabo Verde",),
        fetch={
            "tool_call_id": "call_fetch",
            "bundles": [
                {"country_code": "CPV", "indicator_code": "EG.FEC.RNEW.ZS", "values": _SERIE}
            ],
        },
    )
    estado["rewritten"].intents[0].year_from = de
    estado["rewritten"].intents[0].year_to = ate
    estado["rewritten"].intents[0].last_n_years = ultimos
    return estado


def test_sem_janela_declarada_e_sem_anos_na_pergunta_nao_se_aplica():
    """O comportamento de hoje: sem a versão do prompt que preenche a janela, só
    as perguntas que escrevem os anos são calculadas pelo servidor."""
    assert orchestrator._calculo_determinista(_com_janela()) is None


def test_um_fim_ABERTO_vai_ate_ao_ultimo_ano_com_dados():
    """ "Desde 2010" é from=2010 sem `year_to`: o fim é o último ano COM DADOS, e
    isso só se sabe depois de os buscar (D-05)."""
    estado = _com_janela(de="2010", operacao="cagr")
    forcada = orchestrator._calculo_determinista(estado)
    assert [e["year"] for e in forcada["arguments"]["inputs"]] == ["2010", "2022"]
    assert forcada["arguments"]["operation"] == "cagr"


def test_uma_janela_RELATIVA_conta_para_tras_de_HOJE():
    """ "Na última década" é `last_n_years=10`, e conta-se do CALENDÁRIO — não
    do último ano com dados (ADR 288).

    A série deste fixture acaba em 2022. A versão anterior devolvia 2013–2022 e
    chamava-lhe "a última década", em 2026. Agora devolve o que existe dentro
    da década certa, e o que falta é uma lacuna de cobertura visível nos
    próprios inputs."""
    estado = _com_janela(ultimos=10, operacao="mean")
    with patch.object(orchestrator, "_ano_corrente", return_value=2026):
        forcada = orchestrator._calculo_determinista(estado)
    anos = [e["year"] for e in forcada["arguments"]["inputs"]]
    assert anos == [str(a) for a in range(2016, 2023)]


def test_a_ARIDADE_da_operacao_decide_quantos_pontos_saem_da_janela():
    """A peça que torna isto uma regra e não um juízo: uma operação de DOIS
    inputs leva os dois EXTREMOS da janela — "de quanto cresceu desde 2010" quer
    2010 e o último, não os catorze anos pelo meio — e uma de N leva todos. Está
    declarado na biblioteca (`maximo == 2` contra `maximo is None`)."""
    anos = sorted(_SERIE)
    dois = orchestrator._anos_da_janela(
        _com_janela(de="2010"), anos, operations.OPERACOES["percent_change"]
    )
    muitos = orchestrator._anos_da_janela(
        _com_janela(de="2010"), anos, operations.OPERACOES["mean"]
    )
    assert dois == ["2010", "2022"]
    assert muitos == [str(a) for a in range(2010, 2023)]


def test_uma_janela_sem_pontos_suficientes_nao_se_aplica():
    """`percent_change` quer dois: uma janela que só apanha um ano não dá a
    conta, e alargá-la era o servidor a mudar a pergunta."""
    estado = _com_janela(de="2022", ate="2022")
    assert orchestrator._anos_da_janela(estado, sorted(_SERIE), _OP) == []
    assert orchestrator._calculo_determinista(estado) is None


def test_janelas_diferentes_em_pedidos_diferentes_nao_decidem():
    """A mesma regra do critério e da operação: duas intenções a declarar
    janelas diferentes não dizem qual governa a conta."""
    estado = _com_janela(de="2010")
    estado["rewritten"].intents.append(
        QuestionIntent(text="b", in_scope=True, year_from="2015", operation="percent_change")
    )
    assert orchestrator._janela_da_pergunta(estado) is None
    assert orchestrator._calculo_determinista(estado) is None


def test_a_janela_declarada_manda_mesmo_com_anos_no_texto():
    """O contrário do que eu tinha: a janela DECLARADA é que manda, e os anos
    escritos no texto não a substituem. O D-08 mostrou porquê — "to their 2000
    level" tem um ano no texto que é a BASE, não o ano da comparação."""
    estado = _com_janela(
        de="2012", pergunta="Quanto variou o consumo de Cabo Verde entre 2010 e 2022?"
    )
    forcada = orchestrator._calculo_determinista(estado)
    assert [e["year"] for e in forcada["arguments"]["inputs"]] == ["2012", "2022"]


def test_sem_ano_na_pergunta_o_eixo_dos_paises_usa_o_ano_PARTILHADO():
    """O D-06 não nomeia ano nenhum. O ano é o último em que TODOS os países têm
    dados, que o próprio fetch reporta (`shared_year`, ADR 206) — um facto sobre
    os dados buscados, não um juízo. Lê-se do resultado em vez de se calcular
    aqui: é o mesmo número que o modelo vê, e divergir dele punha o servidor a
    comparar um ano e a resposta outro."""
    fetch = {
        "tool_call_id": "call_fetch",
        "shared_year": 2020,
        "bundles": [
            {
                "country_code": p,
                "indicator_code": "EG.ELC.COAL.ZS",
                "values": {"2019": v - 1, "2020": v},
            }
            for p, v in (("ZAF", 85.0), ("POL", 70.0))
        ],
    }
    estado = _estado(
        pergunta="¿Cuántos puntos porcentuales separan a Sudáfrica de Polonia?",
        operacao="difference",
        paises=("South Africa", "Poland"),
        fetch=fetch,
        de=None,
        ate=None,
    )
    assert orchestrator._janela_da_pergunta(estado) is None
    forcada = orchestrator._calculo_determinista(estado)
    entradas = forcada["arguments"]["inputs"]
    assert [e["country_code"] for e in entradas] == ["ZAF", "POL"]
    assert all(e["year"] == "2020" for e in entradas)


def test_sem_ano_partilhado_o_eixo_dos_paises_nao_se_aplica():
    """Sem um ano em que todos tenham dados, comparar era comparar anos
    diferentes e chamar-lhe a mesma coisa."""
    fetch = {
        "tool_call_id": "call_fetch",
        "bundles": [
            {"country_code": "ZAF", "indicator_code": "EG.ELC.COAL.ZS", "values": {"2020": 85.0}},
            {"country_code": "POL", "indicator_code": "EG.ELC.COAL.ZS", "values": {"2019": 70.0}},
        ],
    }
    estado = _estado(
        pergunta="¿Cuántos puntos separan a Sudáfrica de Polonia?",
        operacao="difference",
        paises=("South Africa", "Poland"),
        fetch=fetch,
        de=None,
        ate=None,
    )
    assert orchestrator._calculo_determinista(estado) is None


def test_o_ano_partilhado_exige_TODOS_os_paises_da_pergunta():
    """Um `shared_year` calculado sobre um subconjunto não serve a pergunta
    inteira."""
    fetch = {
        "tool_call_id": "call_fetch",
        "shared_year": 2020,
        "bundles": [
            {"country_code": "ZAF", "indicator_code": "EG.ELC.COAL.ZS", "values": {"2020": 85.0}}
        ],
    }
    estado = _estado(
        pergunta="¿Cuántos puntos separan a Sudáfrica de Polonia?",
        operacao="difference",
        paises=("South Africa", "Poland"),
        fetch=fetch,
    )
    assert orchestrator._ano_partilhado(estado, ["ZAF", "POL"]) is None
    assert orchestrator._calculo_determinista(estado) is None


# --- não calcular duas vezes (ADR 281) ------------------------------------


def test_o_id_do_servidor_e_reconhecivel_mesmo_depois_do_corte():
    """O `_id_de_chamada` corta pela ESQUERDA no tecto de 64 caracteres da API,
    pelo que o prefixo `trace_id` pode não estar no id. O marcador `-pre-` está
    sempre, e é por ele que o `run_analysis` sabe que a conta já foi feita."""
    from src.agents.tools_registry import _calculo_que_o_servidor_ja_fez

    longo = orchestrator._id_de_chamada("x" * 90, "pre-calc-0")
    assert len(longo) <= 64
    assert "-pre-" in longo

    estado = {"trace_id": "t", "tool_call_results": {longo: {"output": 15.18}}}
    assert _calculo_que_o_servidor_ja_fez(estado) == (longo, {"output": 15.18})


def test_uma_chamada_do_modelo_nao_conta_como_calculo_do_servidor():
    from src.agents.tools_registry import _calculo_que_o_servidor_ja_fez

    estado = {"trace_id": "t", "tool_call_results": {"call_abc123": {"output": 15.18}}}
    assert _calculo_que_o_servidor_ja_fez(estado) is None


def test_um_resultado_que_nao_e_calculo_nao_conta():
    """As resoluções antecipadas também têm ids com `-pre-` (ADR 269), e não são
    cálculos: o que as distingue é a forma do resultado."""
    from src.agents.tools_registry import _calculo_que_o_servidor_ja_fez

    estado = {
        "trace_id": "t",
        "tool_call_results": {"t-pre-i": {"mentions": [{"phrase": "emissões"}]}},
    }
    assert _calculo_que_o_servidor_ja_fez(estado) is None


def test_um_calculo_com_erro_nao_conta():
    from src.agents.tools_registry import _calculo_que_o_servidor_ja_fez

    estado = {
        "trace_id": "t",
        "tool_call_results": {"t-pre-calc-0": {"output": 1.0, "error": "invalid_operation"}},
    }
    assert _calculo_que_o_servidor_ja_fez(estado) is None


@pytest.mark.asyncio
async def test_a_analise_redundante_e_recusada_com_a_MORADA():
    """Medido no D-05: o servidor calculou o CAGR com o `×100` da biblioteca
    (0.233% ao ano), o modelo recalculou a fracção (0.00233) e citou a SUA —
    reintroduzindo o defeito que o cálculo do servidor tinha corrigido.
    Repetir a conta não é só tempo gasto.

    Devolve-se a morada em vez de recalcular: o padrão do ADR 232 — os dados
    ficam, e o que o modelo lê é um endereço para eles."""
    from src.agents import tools_registry

    estado = {
        "trace_id": "t-1",
        "tool_call_results": {
            "t-1-pre-calc-0": {"output": 0.2328, "operation": "cagr", "formula": "..."},
            "call_fetch": {"bundles": []},
        },
    }
    resultado = await tools_registry.run_analysis(
        {"question": "cagr?", "source_tool_call_id": "call_fetch"}, estado
    )
    assert resultado.content["error"] == "already_computed"
    assert resultado.content["existing_result_id"] == "t-1-pre-calc-0"
    # A morada traz o VALOR, para o modelo poder citar sem uma segunda ida.
    assert resultado.content["existing_result"]["output"] == 0.2328


@pytest.mark.asyncio
async def test_uma_analise_COM_DIVISOR_nunca_e_recusada():
    """A guarda estrutural que protege o D-04. Uma análise com divisor é uma
    NORMALIZAÇÃO — per capita, por milhão de dólares — que a biblioteca de
    operações não sabe fazer, logo nunca é repetição.

    Medido no D-04: a pergunta quer o rácio das emissões PER CAPITA, o servidor
    aplicou `ratio` aos valores brutos, e foi o `run_analysis` com divisor que
    deu a resposta certa. Recusá-lo partia o caso."""
    from src.agents import tools_registry

    estado = {
        "trace_id": "t-1",
        "tool_call_results": {
            "t-1-pre-calc-0": {"output": 1.5, "operation": "ratio"},
            "call_fetch": {"bundles": []},
        },
    }
    resultado = await tools_registry.run_analysis(
        {
            "question": "ratio per capita?",
            "source_tool_call_id": "call_fetch",
            "divisor_tool_call_id": "call_pop",
        },
        estado,
    )
    assert resultado.content.get("error") != "already_computed"


@pytest.mark.asyncio
async def test_sem_calculo_do_servidor_a_analise_corre_como_antes():
    """A metade mais importante: nos casos que o servidor não consegue calcular
    — o D-09, o D-02 quando a operação não é declarada — nada muda."""
    from src.agents import tools_registry

    estado = {
        "trace_id": "t-1",
        "tool_call_results": {"call_fetch": {"bundles": []}},
        "prompt_versions": {},
        "token_usage": {},
    }
    # Sem base de dados nem LLM: o prompt é o de teste e a geração de código
    # falha logo — basta ver que o pedido não é recusado por repetição.
    with (
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
        patch("src.tools.llm.complete", AsyncMock(side_effect=TimeoutError)),
        patch("src.agents.tools_registry._record_audit_event", AsyncMock()),
    ):
        resultado = await tools_registry.run_analysis(
            {"question": "x?", "source_tool_call_id": "call_fetch"}, estado
        )
    # Segue o caminho normal: o que importa é NÃO ser recusado por repetição.
    assert resultado.content.get("error") != "already_computed"


# --- a geração de código, com raciocínio mínimo (ADR 282) -----------------


def test_a_geracao_de_codigo_pede_raciocinio_minimo():
    """Medido: com o raciocínio por omissão, gerar o código do D-01 levava 34 s
    e 4443 tokens de SAÍDA para escrever três linhas de Python. Com "minimal",
    2,5 s e 219 tokens — 13x mais rápido, 20x menos tokens.

    O orquestrador já usava "minimal" na escolha de ferramenta (ADR 128) e a
    ingestão também (ADR 129). A geração de código ficou de fora dessa decisão
    por esquecimento, e era a chamada mais lenta do sistema."""
    from src.agents import tools_registry

    assert tools_registry.ANALYSIS_REASONING_EFFORT == "minimal"


@pytest.mark.asyncio
async def test_o_esforco_chega_ao_llm():
    """Sem esta ligação a constante existia e não fazia nada."""
    from src.agents import tools_registry

    chamada = {}

    async def espiao(prompt, **kwargs):
        chamada.update(kwargs)
        raise TimeoutError("basta ver os argumentos")

    estado = {
        "trace_id": "t-1",
        "tool_call_results": {
            "call_fetch": {
                "bundles": [{"country_code": "BRA", "indicator_code": "X", "values": {"2010": 1.0}}]
            }
        },
        "prompt_versions": {},
        "token_usage": {},
    }
    with (
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
        patch("src.tools.llm.complete", espiao),
        patch("src.agents.tools_registry._record_audit_event", AsyncMock()),
    ):
        await tools_registry.run_analysis(
            {"question": "x?", "source_tool_call_id": "call_fetch"}, estado
        )
    assert chamada.get("reasoning_effort") == "minimal"


# --- o "erro" que significa o contrário de uma falha ----------------------


def test_already_computed_nao_e_uma_derivacao_falhada():
    """Medido na corrida: o D-03 e o D-05 saíram `delivered_with_caveats` com a
    resposta CERTA — o D-05 com o CAGR do servidor, 0.233% ao ano — seguida de
    "o sistema conseguia tratá-la mas não chegou a um valor". A frase negava o
    número que a resposta acabara de citar.

    A causa: o `_failed_derivations` dispara quando TODOS os `run_analysis` do
    turno devolvem erro, e o meu `already_computed` é um erro que significa o
    CONTRÁRIO — a conta foi feita pelo servidor e o valor está noutra morada.

    É o modo de falha que este código já registou três vezes (ADR 138, 143,
    251): uma ferramenta passa a servir pedidos e quem julga o resultado não
    sabe. Desta vez a ferramenta nova fui eu."""
    from src.agents import report, tools_registry

    estado = {
        "messages": [
            {
                "role": "assistant",
                "tool_calls": [{"id": "c1", "function": {"name": "run_analysis"}}],
            }
        ],
        "tool_call_results": {"c1": {"error": tools_registry.ALREADY_COMPUTED}},
        "rewritten": None,
        "raw_message": "x",
    }
    assert report._failed_derivations(estado) == []


def test_um_erro_REAL_do_run_analysis_continua_a_ser_uma_falha():
    """A metade que não pode mudar: medido no ADR 111, sete `run_analysis`
    falharam seguidas e a resposta saiu `verified` citando os valores brutos sem
    nunca calcular a percentagem pedida."""
    from src.agents import report
    from src.models.contracts import QuestionIntent, RewrittenQuestion

    estado = {
        "messages": [
            {
                "role": "assistant",
                "tool_calls": [{"id": "c1", "function": {"name": "run_analysis"}}],
            }
        ],
        "tool_call_results": {"c1": {"error": "sandbox_error", "message": "boom"}},
        "rewritten": RewrittenQuestion(
            standalone_question="q",
            used_history=False,
            confidence=1.0,
            intents=[QuestionIntent(text="quanto variou?", in_scope=True, indicator="x")],
        ),
        "raw_message": "quanto variou?",
    }
    assert report._failed_derivations(estado) == ["quanto variou?"]


def test_a_constante_e_a_mesma_dos_dois_lados():
    """Dois literais iguais divergem na primeira vez que um deles muda."""
    from src.agents import tools_registry

    assert tools_registry.ALREADY_COMPUTED == "already_computed"


# --- a janela relativa é ancorada em HOJE (ADR 288) -----------------------


def _com_ultimos(n, ate_ano):
    serie = {str(a): float(a) for a in range(2005, ate_ano + 1)}
    estado = _estado(
        pergunta="Qual é a média da taxa de desemprego da Polónia na última década?",
        operacao="mean",
        paises=("Poland",),
        de=None,
        ate=None,
        ultimos=n,
        fetch={
            "tool_call_id": "call_fetch",
            "bundles": [
                {"country_code": "POL", "indicator_code": "SL.UEM.TOTL.ZS", "values": serie}
            ],
        },
    )
    return estado, sorted(serie)


def test_a_decada_conta_se_do_CALENDARIO_e_nao_dos_dados():
    """`anos[-10:]` dava "os dez últimos COM DADOS", e isso não é "a última
    década": num indicador que acaba em 2022 dava 2013–2022 e chamava-lhe a
    última década, em 2026.

    A década são os dez últimos anos COMPLETOS. O que a série não tiver é uma
    lacuna de cobertura — que o `coverage_ratio` e as notas do `report` já
    reportam — e não uma janela encolhida em silêncio, que responderia a uma
    pergunta diferente sem o dizer."""
    with patch.object(orchestrator, "_ano_corrente", return_value=2026):
        estado, anos = _com_ultimos(10, 2025)
        assert orchestrator._janela_crua(estado, anos) == [str(a) for a in range(2016, 2026)]
        # Com dados só até 2022, a janela é a MESMA e o que falta não aparece.
        estado, anos = _com_ultimos(10, 2022)
        assert orchestrator._janela_crua(estado, anos) == [str(a) for a in range(2016, 2023)]


def test_os_ultimos_cinco_anos_sao_os_cinco_COMPLETOS():
    with patch.object(orchestrator, "_ano_corrente", return_value=2026):
        estado, anos = _com_ultimos(5, 2025)
        assert orchestrator._janela_crua(estado, anos) == ["2021", "2022", "2023", "2024", "2025"]


def _conta_sobre(*anos):
    morada = {"country_code": "EGY", "indicator_code": "PM25"}
    return {
        "output": 43.28,
        "operation": "mean",
        "inputs_used": [{**morada, "year": str(a)} for a in anos],
    }


def _com_a_serie_do_egito(estado, ultimo):
    valores = {str(a): (float(a) if a <= ultimo else None) for a in range(2005, 2026)}
    serie = {
        "country_code": "EGY",
        "indicator_code": "PM25",
        "values": valores,
        "first_year": 2005,
        "last_year": ultimo,
    }
    return {**estado, "tool_call_results": {"c1": {"bundles": [serie]}}}


def test_o_periodo_da_conta_e_dito_quando_os_dados_nao_enchem_a_janela():
    """Produção, 2026-12-27: a média de 2016-2023 saiu como "2014-2023" (ADR 462).
    Também num `compute` chamado pelo modelo, sem a marca do servidor."""
    with patch.object(orchestrator.referencias, "_ano_corrente", return_value=2026):
        estado, _ = _com_ultimos(10, 2023)
        estado = _com_a_serie_do_egito(estado, 2023)
        saida = orchestrator._com_a_leitura_do_calculo(
            estado, {"id": "call_modelo"}, _conta_sobre(*range(2016, 2024))
        )
    assert "2016–2023" in saida["server_reading"]
    assert "2024, 2025" in saida["server_reading"]


def test_a_janela_relativa_e_dita_ao_lado_dos_dados():
    """Sem a operação declarada a conta é do modelo, e ele escolhia 2014-2023
    (ADR 462): a janela tem de vir com os dados."""
    with patch.object(orchestrator, "_ano_corrente", return_value=2026):
        estado, _ = _com_ultimos(10, 2023)
        serie = {str(a): float(a) for a in range(2005, 2024)}
        saida = orchestrator._com_a_nota_do_servidor(
            estado, {"bundles": [{"country_code": "EGY", "values": serie}]}
        )
        vazia = orchestrator._com_a_nota_do_servidor(
            estado, {"bundles": [{"country_code": "EGY", "values": {"2001": 1.0}}]}
        )
    assert "2016-2025" in saida["server_note"]
    assert "EGY: 2016-2023" in saida["server_note"]
    assert "EGY: no year" in vazia["server_note"]


def test_o_periodo_so_se_diz_quando_faltam_dados_tambem_com_anos_nomeados():
    """Uma regra só para "última década" e para "de 2016 a 2025" (ADR 470)."""
    with patch.object(orchestrator.referencias, "_ano_corrente", return_value=2026):
        cheia = _com_a_serie_do_egito(_com_ultimos(10, 2025)[0], 2025)
        assert orchestrator._periodo_do_calculo(cheia, _conta_sobre(*range(2016, 2026))) is None
        nomeada = _com_a_serie_do_egito(_estado(de="2016", ate="2025"), 2023)
        dito = orchestrator._periodo_do_calculo(nomeada, _conta_sobre(2016, 2023))
        assert "2016–2023" in dito and "2024, 2025" in dito


def test_o_ano_corrente_e_isolavel():
    """Uma janela ancorada no calendário muda de resposta todos os anos, e um
    teste que dependa do relógio real falha sozinho em Janeiro."""
    with patch.object(orchestrator, "_ano_corrente", return_value=2030):
        estado, anos = _com_ultimos(5, 2025)
        assert orchestrator._janela_crua(estado, anos) == ["2025"]


def test_o_fim_aberto_nunca_passa_de_hoje():
    """Um dado publicado com ano futuro não faz a janela saltar para lá."""
    estado = _estado(de="2010", ate=None)
    with patch.object(orchestrator, "_ano_corrente", return_value=2026):
        anos = [str(a) for a in range(2010, 2029)]
        assert orchestrator._janela_crua(estado, anos)[-1] == "2026"


# --- o FIM do intervalo também é do servidor (ADR 291) --------------------


def _pendente(**args):
    return {"id": "c1", "name": "fetch_indicator_data", "arguments": args}


def test_o_fim_do_intervalo_cai_quando_a_pergunta_nao_nomeia_fim():
    """Medido no D-08: a pergunta é "normalise to their 2000 level" — sem fim — e
    o modelo buscou 2000–2022. Como os dados param em 2022, a correcção do fim
    aberto (ADR 289) não tinha 2024 para onde levar a resposta: o fim já tinha
    sido cortado ANTES, na busca.

    O guarda do `year` é uma regex sobre o texto e aqui não serve: a pergunta
    menciona 2000, e uma regex não distingue uma BASE de um fim. Quem distingue
    é o Contextualizador, com `year_to=None`."""
    estado = _estado(de="2000", ate=None)
    saida = orchestrator._sem_o_ano_que_a_pergunta_nao_nomeia(
        estado, _pendente(indicator_code="X", year_range_start=2000, year_range_end=2022)
    )
    assert saida["year_range_end"] is None
    assert saida["year_range_start"] == 2000  # o início é da pergunta


def test_um_fim_DECLARADO_pela_pergunta_mantem_se():
    """ "Entre 2010 e 2022" nomeia o fim: o 2022 é dela e não se toca."""
    estado = _estado(de="2010", ate="2022")
    saida = orchestrator._sem_o_ano_que_a_pergunta_nao_nomeia(
        estado, _pendente(indicator_code="X", year_range_start=2010, year_range_end=2022)
    )
    assert saida["year_range_end"] == 2022


def test_sem_janela_declarada_nao_se_mexe_no_intervalo():
    """Sem o campo preenchido — uma versão antiga do prompt do Contextualizador
    — o comportamento é o de antes."""
    estado = _estado(de=None, ate=None)
    saida = orchestrator._sem_o_ano_que_a_pergunta_nao_nomeia(
        estado, _pendente(indicator_code="X", year_range_end=2022)
    )
    assert saida["year_range_end"] == 2022


def test_uma_ferramenta_que_nao_decide_anos_fica_intacta():
    estado = _estado(de="2000", ate=None)
    pendente = {"id": "c1", "name": "run_analysis", "arguments": {"year_range_end": 2022}}
    assert (
        orchestrator._sem_o_ano_que_a_pergunta_nao_nomeia(estado, pendente)["year_range_end"]
        == 2022
    )


def test_um_ano_que_a_pergunta_NAO_nomeia_cai():
    """O buraco que a sonda ao vivo destapou no D-08. A guarda do
    `year_range_end` (ADR 291) funcionou — e o modelo fez logo duas buscas de
    ANO ÚNICO, 2000 e 2022, e o 2022 passou.

    A regex pergunta "a pergunta menciona ALGUM ano?"; ela encontra o 2000 de
    "to their 2000 level" e por isso mantinha qualquer ano. A pergunta nomeia
    2000 e nunca 2022."""
    estado = _estado(de="2000", ate=None)
    mantido = orchestrator._sem_o_ano_que_a_pergunta_nao_nomeia(
        estado, _pendente(indicator_code="X", year=2000)
    )
    caido = orchestrator._sem_o_ano_que_a_pergunta_nao_nomeia(
        estado, _pendente(indicator_code="X", year=2022)
    )
    assert mantido["year"] == 2000
    assert caido["year"] is None


def test_os_dois_anos_de_uma_janela_fechada_mantem_se():
    """ "Entre 2010 e 2022" nomeia os dois: ambos são da pergunta."""
    estado = _estado(de="2010", ate="2022")
    for ano in (2010, 2022):
        saida = orchestrator._sem_o_ano_que_a_pergunta_nao_nomeia(
            estado, _pendente(indicator_code="X", year=ano)
        )
        assert saida["year"] == ano
    fora = orchestrator._sem_o_ano_que_a_pergunta_nao_nomeia(
        estado, _pendente(indicator_code="X", year=2016)
    )
    assert fora["year"] is None


def test_sem_janela_declarada_a_regra_antiga_continua():
    """Uma janela relativa ("na última década") não nomeia anos, e aí a decisão
    volta a ser a de antes — o servidor decide o ano."""
    estado = _estado(de=None, ate=None, ultimos=10)
    saida = orchestrator._sem_o_ano_que_a_pergunta_nao_nomeia(
        estado, _pendente(indicator_code="X", year=2022)
    )
    assert saida["year"] is None


def test_a_serie_de_um_pais_e_a_UNIAO_das_buscas():
    """Medido ao vivo no D-08 (ADR 293): o modelo buscou a série inteira e
    DEPOIS uma busca só de 2000. A versão anterior deduplicava por (indicador,
    país) guardando a PRIMEIRA — se a de 2000 chegasse primeiro, a série
    completa era descartada, os anos comuns davam um só, e com dois países o
    eixo virava "países": o servidor comparou a Etiópia em 2000 com o Vietname
    em 2000 e produziu 21.627, outra vez."""
    estado = _estado(de="2000", ate=None, paises=("Ethiopia", "Vietnam"))
    estado["tool_call_results"] = {
        # A busca estreita PRIMEIRO, que é a ordem que destapou o defeito.
        "call_so_2000": {
            "bundles": [
                {"country_code": p, "indicator_code": "SH.DYN.MORT", "values": {"2000": v}}
                for p, v in (("ETH", 140.1), ("VNM", 30.3))
            ]
        },
        "call_serie": {
            "bundles": [
                {
                    "country_code": p,
                    "indicator_code": "SH.DYN.MORT",
                    "values": {"2000": a, "2022": b, "2024": c},
                }
                for p, a, b, c in (("ETH", 140.1, 68.1, 44.5), ("VNM", 30.3, 18.4, 17.3))
            ]
        },
    }
    series = orchestrator._series_buscadas(estado, ["ETH", "VNM"])
    assert len(series) == 2
    for _, _, _, valores in series:
        assert sorted(valores) == ["2000", "2022", "2024"]
    # E com a série completa o eixo é o TEMPO, uma conta por país.
    calculos = orchestrator._calculos_da_pergunta(estado, operations.OPERACOES["index_to_base"])
    assert len(calculos) == 2
    for calculo in calculos:
        anos = [e["year"] for e in calculo["inputs"]]
        assert anos == ["2000", "2024"]  # os EXTREMOS da janela, até ao mais recente
        assert len({e["country_code"] for e in calculo["inputs"]}) == 1


def test_qual_MELHOROU_mais_nao_se_calcula_com_um_ano_so():
    """Medido ao vivo no D-08 (ADR 295): numa corrida o modelo buscou apenas
    2000, e o eixo dos países fez o servidor comparar a Etiópia em 2000 com o
    Vietname em 2000 — 21.627 — e chamar-lhe "qual melhorou mais". Um único ano
    não tem mudança para medir."""
    fetch = {
        "tool_call_id": "call_fetch",
        "shared_year": 2000,
        "bundles": [
            {"country_code": p, "indicator_code": "SH.DYN.MORT", "values": {"2000": v}}
            for p, v in (("ETH", 140.1), ("VNM", 30.3))
        ],
    }
    estado = _estado(
        pergunta=(
            "Normalise Ethiopia's and Vietnam's under-5 mortality and say which improved more."
        ),
        operacao="index_to_base",
        paises=("Ethiopia", "Vietnam"),
        de=None,
        ate=None,
        fetch=fetch,
    )
    estado["rewritten"].intents[0].selection_criterion = "largest_decrease"
    assert orchestrator._criterio_de_mudanca(estado) is True
    assert orchestrator._calculo_determinista(estado) is None


def test_qual_e_o_MAIS_ALTO_calcula_se_com_um_ano():
    """A outra metade: `highest`/`lowest` são sobre o NÍVEL, e um ano basta."""
    fetch = {
        "tool_call_id": "call_fetch",
        "shared_year": 2024,
        "bundles": [
            {"country_code": p, "indicator_code": "SH.DYN.MORT", "values": {"2024": v}}
            for p, v in (("ETH", 44.5), ("VNM", 17.3))
        ],
    }
    estado = _estado(
        pergunta="Which of Ethiopia and Vietnam has the highest under-5 mortality?",
        operacao=None,
        paises=("Ethiopia", "Vietnam"),
        de=None,
        ate=None,
        fetch=fetch,
    )
    estado["rewritten"].intents[0].selection_criterion = "highest"
    assert orchestrator._criterio_de_mudanca(estado) is False
    calculos = orchestrator._calculos_da_pergunta(estado, operations.OPERACOES["identity"])
    assert len(calculos) == 1
    assert [e["country_code"] for e in calculos[0]["inputs"]] == ["ETH", "VNM"]


# --- o servidor DIZ ao modelo o que sabe (ADR 298) ------------------------


_CONTENT = {
    "indicator_code": "SH.DYN.MORT",
    "bundles": [
        {
            "country_code": "ETH",
            "indicator_code": "SH.DYN.MORT",
            "values": {"2000": 140.1, "2022": 68.1, "2024": 44.5},
            "last_year": 2024,
        }
    ],
}


def test_com_fim_aberto_a_nota_aponta_o_ano_mais_recente():
    """O `last_year` já ia no resultado, e medido em cinco corridas o modelo
    escolhia 2022 de qualquer modo. A informação estar lá não basta: tem de
    estar APONTADA.

    No RESULTADO da ferramenta e não no prompt — é o canal a que ele reage. As
    seis recusas deste sistema funcionam por aí, e quatro versões do prompt do
    orquestrador não mudaram um hábito (ADR 268)."""
    estado = _estado(de="2000", ate=None)
    saida = orchestrator._com_a_nota_do_servidor(estado, _CONTENT)
    assert "2024" in saida["server_note"]
    assert "no end year" in saida["server_note"]


def test_com_o_fim_NOMEADO_nao_ha_nota():
    """Se a pergunta diz "entre 2010 e 2022", o ano é dela e não há nada a
    apontar."""
    estado = _estado(de="2010", ate="2022")
    assert "server_note" not in orchestrator._com_a_nota_do_servidor(estado, _CONTENT)


def test_sem_janela_declarada_nao_ha_nota():
    estado = _estado(de=None, ate=None)
    assert "server_note" not in orchestrator._com_a_nota_do_servidor(estado, _CONTENT)


def test_um_resultado_com_erro_nao_leva_nota():
    estado = _estado(de="2000", ate=None)
    erro = {"error": "api_timeout", "message": "..."}
    assert orchestrator._com_a_nota_do_servidor(estado, erro) == erro


def test_um_resultado_que_nao_e_de_dados_passa_intacto():
    """As resoluções e as análises não têm `bundles` — e uma nota sobre anos ali
    não significaria nada."""
    estado = _estado(de="2000", ate=None)
    mencoes = {"mentions": [{"phrase": "under-5 mortality"}]}
    assert orchestrator._com_a_nota_do_servidor(estado, mencoes) == mencoes


# --- a janela que a operação exige (ADR 301) -------------------------------

_D08 = (
    "Normalise Ethiopia's and Vietnam's under-5 mortality to their 2000 level "
    "and say which improved more."
)


def test_um_indice_com_um_ano_nomeado_tem_janela_de_fim_aberto():
    """D-08: o Contextualizador deixou o `year_from` vazio em 3 de 6 corridas.
    O 2000 de um índice só pode ser a BASE, e o fim é o último ano com dados."""
    estado = _estado(pergunta=_D08, operacao="index_to_base", de=None, ate=None)
    assert orchestrator._janela_da_pergunta(estado) == {"de": "2000", "ate": None, "ultimos": None}


def test_a_regra_nao_vale_para_operacoes_que_comparam_paises_no_mesmo_ano():
    """`percent_change` e `difference` servem também o eixo dos países: aí um
    ano nomeado é O ano da comparação, e torná-lo início de janela reabria o
    erro do ADR 285 pelo lado oposto."""
    for operacao in ("percent_change", "difference", None):
        estado = _estado(pergunta=_D08, operacao=operacao, de=None, ate=None)
        assert orchestrator._janela_da_pergunta(estado) is None


def test_dois_anos_nomeados_nao_dizem_qual_e_a_base():
    estado = _estado(
        pergunta="Index Ethiopia's under-5 mortality to 2000 and compare with 2010.",
        operacao="index_to_base",
        de=None,
        ate=None,
    )
    assert orchestrator._janela_da_pergunta(estado) is None


def test_uma_janela_declarada_continua_a_mandar():
    estado = _estado(pergunta=_D08, operacao="index_to_base", de="2005", ate="2015")
    assert orchestrator._janela_da_pergunta(estado) == {
        "de": "2005",
        "ate": "2015",
        "ultimos": None,
    }


# --- a leitura do cálculo, no resultado que o modelo lê (ADR 302) ------------


def _indice(pais: str, base: float, fim: float) -> dict:
    return {
        "output": round(fim / base * 100, 3),
        "operation": "index_to_base",
        "inputs_used": [
            {"country_code": pais, "indicator_code": "SH.DYN.MORT", "year": "2000", "value": base},
            {"country_code": pais, "indicator_code": "SH.DYN.MORT", "year": "2024", "value": fim},
        ],
    }


def _estado_d08(**overrides) -> dict:
    estado = _estado(
        pergunta=_D08,
        operacao="index_to_base",
        de="2000",
        ate=None,
        paises=("Ethiopia", "Vietnam"),
        **overrides,
    )
    intent = (
        estado["rewritten"]
        .intents[0]
        .model_copy(update={"selection_criterion": "largest_decrease"})
    )
    estado["rewritten"] = estado["rewritten"].model_copy(update={"intents": [intent]})
    return estado


def test_o_indice_diz_a_direccao_e_que_menor_e_maior_queda():
    """D-08 ×5: em três corridas o modelo leu 57.096 como "mais melhoria" do que
    31.763. O sentido não estava escrito em lado nenhum."""
    leitura = orchestrator._sentido_de_um_calculo(_indice("ETH", 140.1, 44.5))
    assert "FELL" in leitura
    assert "LOWER index means a LARGER fall" in leitura
    assert "not the size of the change" in leitura


def test_a_leitura_nao_traz_numeros_novos():
    """Invariante #1: "caiu 68,2%" seria um valor sem morada. Os únicos
    números da nota são os que o resultado já traz."""
    import re

    resultado = _indice("ETH", 140.1, 44.5)
    leitura = orchestrator._sentido_de_um_calculo(resultado)
    numeros = set(re.findall(r"\d+(?:\.\d+)?", leitura))
    assert numeros <= {str(resultado["output"]), "2000", "2024", "100"}


def test_no_ultimo_calculo_o_servidor_diz_quem_ganha():
    estado = _estado_d08()
    estado["tool_call_results"]["t-pre-calc-0"] = _indice("ETH", 140.1, 44.5)
    nota = orchestrator._vencedor_dos_calculos(
        estado, {"id": "t-pre-calc-1"}, _indice("VNM", 30.3, 17.3)
    )
    assert nota is not None and "the answer is ETH" in nota


def test_sem_todos_os_paises_calculados_nao_ha_vencedor():
    """Eleger entre um subconjunto respondia a outra pergunta."""
    estado = _estado_d08()
    assert (
        orchestrator._vencedor_dos_calculos(
            estado, {"id": "t-pre-calc-0"}, _indice("ETH", 140.1, 44.5)
        )
        is None
    )


def test_sem_criterio_declarado_nao_ha_vencedor():
    estado = _estado(
        pergunta=_D08, operacao="index_to_base", de="2000", ate=None, paises=("Ethiopia", "Vietnam")
    )
    estado["tool_call_results"]["t-pre-calc-0"] = _indice("ETH", 140.1, 44.5)
    assert (
        orchestrator._vencedor_dos_calculos(
            estado, {"id": "t-pre-calc-1"}, _indice("VNM", 30.3, 17.3)
        )
        is None
    )


def test_a_leitura_so_entra_nos_calculos_do_servidor():
    """Um `compute` que não é do servidor não tem a marca, e fica como estava."""
    resultado = _indice("ETH", 140.1, 44.5)
    estado = _estado_d08()
    assert orchestrator._com_a_leitura_do_calculo(estado, {"id": "call_x"}, resultado) == resultado
    lido = orchestrator._com_a_leitura_do_calculo(estado, {"id": "t-pre-calc-0"}, resultado)
    assert "server_reading" in lido


# --- a variação que acompanha um índice (ADR 303) ---------------------------


def _compute_com(operacao: str, pais: str = "BRA") -> dict:
    import json

    indicador = "EN.GHG.ALL.MT.CE.AR5"
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": f"c-{operacao}",
                "type": "function",
                "function": {
                    "name": "compute",
                    "arguments": json.dumps(
                        {
                            "operation": operacao,
                            "inputs": [
                                {"country_code": pais, "indicator_code": indicador, "year": "2010"},
                                {"country_code": pais, "indicator_code": indicador, "year": "2022"},
                            ],
                        }
                    ),
                },
            }
        ],
    }


def test_depois_do_indice_o_servidor_calcula_a_variacao_com_os_mesmos_pontos():
    """D-08: duas de cinco respostas usavam o índice como TAMANHO da melhoria,
    porque não tinham outro número. O servidor dá-lho, com morada."""
    estado = _estado(operacao="index_to_base")
    primeiro = orchestrator._calculo_determinista(estado)
    assert primeiro["arguments"]["operation"] == "index_to_base"

    estado["messages"] = [*estado["messages"], _compute_com("index_to_base")]
    segundo = orchestrator._calculo_determinista(estado)
    assert segundo is not None
    assert segundo["arguments"]["operation"] == "percent_change"
    assert segundo["arguments"]["inputs"] == primeiro["arguments"]["inputs"]
    assert "-pre-calc-" in segundo["id"]

    estado["messages"] = [*estado["messages"], _compute_com("percent_change")]
    assert orchestrator._calculo_determinista(estado) is None


def test_depois_da_mudanca_absoluta_o_servidor_calcula_a_variacao_percentual():
    """ADR 421: com só a mudança absoluta, o modelo fazia a percentagem de
    cabeça. O servidor dá-lha, com os mesmos dois pontos e sem ida ao modelo."""
    estado = _estado(operacao="difference")
    primeiro = orchestrator._calculo_determinista(estado)
    assert primeiro["arguments"]["operation"] == "change"

    estado["messages"] = [*estado["messages"], _compute_com("change")]
    segundo = orchestrator._calculo_determinista(estado)
    assert segundo["arguments"]["operation"] == "percent_change"
    assert [e["year"] for e in segundo["arguments"]["inputs"]] == ["2010", "2022"]
    assert "-pre-calc-" in segundo["id"]

    estado["messages"] = [*estado["messages"], _compute_com("percent_change")]
    assert orchestrator._calculo_determinista(estado) is None


def test_numa_serie_em_percentagem_a_mudanca_nao_ganha_variacao_relativa():
    """Pontos percentuais: um "aumentou 40%" ao lado lê-se como pontos."""
    fetch = {
        **_FETCH,
        "indicator_code": "EN.GHG.ALL.MT.CE.AR5",
        "indicator_name": "Access to electricity (% of population)",
    }
    estado = _estado(operacao="difference", fetch=fetch)
    estado["messages"] = [*estado["messages"], _compute_com("change")]
    assert orchestrator._calculo_determinista(estado) is None


_FETCH_DOIS = {
    "tool_call_id": "call_fetch",
    "bundles": [
        {"country_code": "AGO", "indicator_code": "EG.ELC.ACCS.ZS", "values": {"2022": 48.5}},
        {"country_code": "MOZ", "indicator_code": "EG.ELC.ACCS.ZS", "values": {"2022": 33.2}},
    ],
}


def test_dois_paises_num_ano_sem_conta_declarada_levam_a_distancia():
    """ADR 423: a diferença escrita de cabeça (15.30) era marcada sem fonte."""
    estado = _estado(
        pergunta="Compara o acesso a eletricidade de Angola e Moçambique em 2022.",
        operacao=None,
        de="2022",
        ate="2022",
        paises=("Angola", "Mozambique"),
        fetch=_FETCH_DOIS,
    )
    forcada = orchestrator._calculo_determinista(estado)
    assert forcada["arguments"]["operation"] == "gap"
    assert {e["country_code"] for e in forcada["arguments"]["inputs"]} == {"AGO", "MOZ"}


@pytest.mark.parametrize(
    "mudanca",
    [
        {"paises": ("Angola", "Mozambique", "Zambia")},
        {"de": "2010"},
        {"operacao": "ratio"},
    ],
)
def test_a_distancia_so_entre_dois_paises_num_ano_sem_conta(mudanca):
    base = {
        "operacao": None,
        "de": "2022",
        "ate": "2022",
        "paises": ("Angola", "Mozambique"),
        "fetch": _FETCH_DOIS,
    }
    estado = _estado(**{**base, **mudanca})
    assert orchestrator._distancia_entre_dois_paises(estado) is None


def test_outras_operacoes_nao_ganham_variacao():
    """Uma variação percentual JÁ É o tamanho da mudança."""
    estado = _estado(operacao="percent_change")
    estado["messages"] = [*estado["messages"], _compute_com("percent_change")]
    assert orchestrator._calculo_determinista(estado) is None


def test_a_variacao_nao_entra_na_eleicao():
    """Só a operação da pergunta elege; a variação é outra quantidade."""
    estado = _estado_d08()
    estado["tool_call_results"]["t-pre-calc-0"] = _indice("ETH", 140.1, 44.5)
    estado["tool_call_results"]["t-pre-calc-1"] = _indice("VNM", 30.3, 17.3)
    variacao = {
        **_indice("ETH", 140.1, 44.5),
        "operation": "percent_change",
        "output": -68.237,
    }
    nota = orchestrator._vencedor_dos_calculos(estado, {"id": "t-pre-calc-var-0"}, variacao)
    assert nota is not None and "the answer is ETH" in nota


def test_a_leitura_do_indice_aponta_para_a_variacao():
    leitura = orchestrator._sentido_de_um_calculo(_indice("ETH", 140.1, 44.5))
    assert "cite the server's percent_change result for ETH" in leitura


# --- a escolha de uma resposta que é um ano (ADR 304) ------------------------

_PERDA_ETH = {
    "tool_call_id": "call_fetch",
    "bundles": [
        {
            "country_code": "ETH",
            "indicator_code": "PRIMARY.FOREST.LOSS",
            "values": {"2021": 9000.0, "2022": 12000.0, "2023": 21000.0, "2024": 15000.0},
        }
    ],
}


def _estado_d07(citados: list[dict]) -> dict:
    estado = _estado(
        pergunta="Qual foi o ano com maior perda de floresta primária na Etiópia?",
        operacao=None,
        de=None,
        ate=None,
        paises=("Ethiopia",),
        fetch=_PERDA_ETH,
    )
    estado["cited_values"] = citados
    return estado


def _ano(ano: str, campo: str = "year", placeholder: str = "v1") -> dict:
    return {
        "placeholder": placeholder,
        "value": float(ano),
        "country_code": "ETH",
        "year": ano,
        "field": campo,
        "kind": "measured",
    }


def test_um_ano_citado_que_e_o_maximo_da_serie_e_a_escolha():
    """D-07: a MESMA resposta passava ou falhava conforme o modelo preenchia o
    `answer_selects`. Com uma só citação, e um ano, não há mais nada a eleger."""
    assert orchestrator._selecao_de_um_ano(_estado_d07([_ano("2023")])) == "v1"


def test_o_minimo_tambem_e_um_extremo():
    assert orchestrator._selecao_de_um_ano(_estado_d07([_ano("2021")])) == "v1"


def test_um_ano_que_nao_e_extremo_de_nada_nao_e_declarado():
    assert orchestrator._selecao_de_um_ano(_estado_d07([_ano("2022")])) is None


def test_um_valor_e_nao_um_ano_nao_e_declarado():
    assert orchestrator._selecao_de_um_ano(_estado_d07([_ano("2023", campo="value")])) is None


def test_duas_citacoes_nao_dizem_qual_e_a_escolha():
    citados = [_ano("2023"), _ano("2021", placeholder="v2")]
    assert orchestrator._selecao_de_um_ano(_estado_d07(citados)) is None


# --- a diferença ao longo do tempo é fim menos início (ADR 305) -------------


def test_a_diferenca_no_tempo_passa_a_change_por_ordem_cronologica():
    """N-13: "quantos pontos aumentou de 18.1 (2005) para 31.3 (2020)" saía
    −13.2, porque a `difference` é primeiro menos segundo."""
    entradas = [
        {"country_code": "PRT", "indicator_code": "X", "year": "2020"},
        {"country_code": "PRT", "indicator_code": "X", "year": "2005"},
    ]
    conta, ordenadas = orchestrator._operacao_no_eixo("difference", entradas)
    assert conta == "change"
    assert [e["year"] for e in ordenadas] == ["2005", "2020"]
    assert operations.calcular("change", [18.1, 31.3], [2005, 2020])[0] == 31.3 - 18.1


def test_a_diferenca_entre_paises_fica_na_ordem_da_pergunta():
    """N-02: "o Chile do que a Bolívia" é CHL − BOL, e passou."""
    entradas = [
        {"country_code": "CHL", "indicator_code": "X", "year": "2019"},
        {"country_code": "BOL", "indicator_code": "X", "year": "2019"},
    ]
    assert orchestrator._operacao_no_eixo("difference", entradas) == ("difference", entradas)


def test_a_maior_queda_elege_o_mesmo_com_change_e_com_difference():
    """D-02: o sinal de "maior" vem com a operação, por isso trocar a forma da
    conta não troca o vencedor."""
    candidatos = {
        "AGO": ([161711.0, 247979.0], [2015, 2020]),
        "ETH": ([10276.0, 17981.0], [2015, 2020]),
        "ZAF": ([70157.0, 62247.0], [2015, 2020]),
    }
    for nome in ("difference", "change"):
        assert operations.selecionar(nome, candidatos, "largest_decrease").vencedores == ["ZAF"]


def test_a_change_e_interna():
    """É o servidor que a escolhe pelo eixo; a pergunta declara `difference`."""
    assert "change" in operations.INTERNAS


# --- o ano onde a resposta o pede, corrigido pelo servidor (ADR 306) --------


def _estado_ano(pergunta: str, resposta: str, citados: list[dict]) -> dict:
    estado = _estado_d07(citados)
    estado["rewritten"] = estado["rewritten"].model_copy(update={"standalone_question": pergunta})
    estado["raw_message"] = pergunta
    estado["final_answer"] = resposta
    return estado


def _valor(ano: str, valor: float, placeholder: str = "v1") -> dict:
    return {
        "placeholder": placeholder,
        "value": valor,
        "country_code": "ETH",
        "year": ano,
        "field": "value",
        "kind": "measured",
    }


def test_a_pergunta_pede_o_ano_e_a_unica_citacao_e_a_quantidade():
    """N-07: "In which year ...?" → "...highest tree cover loss in {v1}", com v1
    a citar a quantidade de BRA/2016. A frase não diz "ano", a pergunta diz."""
    estado = _estado_ano(
        "In which year did Ethiopia record its highest primary forest loss?",
        "Ethiopia recorded its highest primary forest loss in {v1}.",
        [_valor("2023", 21000.0)],
    )
    [corrigido] = orchestrator._com_o_ano_onde_ele_e_pedido(estado)
    assert corrigido["field"] == "year" and corrigido["value"] == 2023.0


def test_em_portugues_tambem():
    """N-08: "Em que ano foi mais baixa ...?" → "foi mais baixa em {v1}"."""
    estado = _estado_ano(
        "Em que ano foi mais baixa a perda de floresta primária na Etiópia?",
        "Foi mais baixa em {v1}.",
        [_valor("2021", 9000.0)],
    )
    assert orchestrator._com_o_ano_onde_ele_e_pedido(estado)[0]["field"] == "year"


def test_o_ano_e_a_quantidade_juntos_ficam_como_estao():
    """D-07 nas corridas que passavam: "foi {v1}, com {v2} hectares"."""
    citados = [_ano("2023"), _valor("2023", 21000.0, placeholder="v2")]
    estado = _estado_ano(
        "Qual foi o ano com maior perda de floresta primária na Etiópia?",
        "Foi {v1}, com {v2} hectares.",
        citados,
    )
    assert orchestrator._com_o_ano_onde_ele_e_pedido(estado) == citados


def test_uma_pergunta_que_nao_pede_ano_fica_como_esta():
    citados = [_valor("2023", 21000.0)]
    estado = _estado_ano(
        "Quanto foi a perda de floresta primária na Etiópia em 2023?",
        "Foi {v1} hectares.",
        citados,
    )
    assert orchestrator._com_o_ano_onde_ele_e_pedido(estado) == citados


def test_depois_da_correcao_o_servidor_declara_a_escolha():
    """A correcção é o que deixa a regra do ADR 304 reconhecer a resposta."""
    estado = _estado_ano(
        "In which year did Ethiopia record its highest primary forest loss?",
        "Ethiopia recorded its highest primary forest loss in {v1}.",
        [_valor("2023", 21000.0)],
    )
    estado["cited_values"] = orchestrator._com_o_ano_onde_ele_e_pedido(estado)
    assert orchestrator._selecao_de_um_ano(estado) == "v1"


def test_o_ano_e_a_quantidade_do_mesmo_ponto_sao_uma_escolha():
    """D-07, uma corrida em três: "foi {v1}, com {v2} hectares"."""
    citados = [_ano("2023"), _valor("2023", 21000.0, placeholder="v2")]
    assert orchestrator._selecao_de_um_ano(_estado_d07(citados)) == "v1"


def test_uma_citacao_de_outro_ponto_ja_e_uma_lista():
    citados = [_ano("2023"), _valor("2021", 9000.0, placeholder="v2")]
    assert orchestrator._selecao_de_um_ano(_estado_d07(citados)) is None


# --- o nome onde o número se repete (ADR 307) -------------------------------


def _zaf(placeholder: str, valor: float = -7910.0) -> dict:
    return {
        "placeholder": placeholder,
        "value": valor,
        "country_code": "ZAF",
        "field": "value",
        "kind": "computed",
        "inputs": [
            {"country_code": "ZAF", "indicator_code": "AG.LND.FRLS.HA", "year": "2015"},
            {"country_code": "ZAF", "indicator_code": "AG.LND.FRLS.HA", "year": "2020"},
        ],
    }


def test_dois_marcadores_do_mesmo_ponto_o_primeiro_e_o_nome():
    """D-02: "{v1} had the largest drop (change of {v2} hectares)", v1 = v2."""
    estado = _estado()
    estado["final_answer"] = (
        "Between 2015 and 2020, {v1} had the largest drop in tree cover loss "
        "(change of {v2} hectares)."
    )
    estado["cited_values"] = [_zaf("v1"), _zaf("v2")]
    v1, v2 = orchestrator._com_o_nome_onde_o_numero_se_repete(estado)
    assert v1["field"] == "country_name"
    assert v2["field"] == "value"


def test_numeros_iguais_de_pontos_diferentes_ficam_como_estao():
    """Dois países com o mesmo valor é o que o detector do ADR 201 procura."""
    outro = {**_zaf("v2"), "country_code": "AGO"}
    estado = _estado()
    estado["final_answer"] = "{v1} and {v2} fell by the same amount."
    estado["cited_values"] = [_zaf("v1"), outro]
    assert all(
        c["field"] == "value" for c in orchestrator._com_o_nome_onde_o_numero_se_repete(estado)
    )


def test_o_mesmo_ponto_em_frases_diferentes_fica_como_esta():
    """Com o nome ESCRITO, os dois marcadores são valores."""
    estado = _estado()
    estado["tool_call_results"] = {"call_f": _PERDA_TRES}
    estado["locale"] = "en"
    estado["final_answer"] = "South Africa fell by {v1}. That is {v2} hectares."
    estado["cited_values"] = [_zaf("v1"), _zaf("v2")]
    assert all(
        c["field"] == "value" for c in orchestrator._com_o_nome_onde_o_numero_se_repete(estado)
    )


# --- uma citação calculada atribuída ao país que a reproduz (ADR 308) -------

_PERDA_TRES = {
    "bundles": [
        {"country_code": p, "indicator_code": "AG.LND.FRLS.HA", "values": v}
        for p, v in (
            ("AGO", {"2015": 161711.0, "2020": 247979.0}),
            ("ETH", {"2015": 10276.0, "2020": 17981.0}),
            ("ZAF", {"2015": 70157.0, "2020": 62247.0}),
        )
    ]
}


def _seis_inputs() -> list[dict]:
    return [
        {
            "source_tool_call_id": "call_f",
            "country_code": p,
            "indicator_code": "AG.LND.FRLS.HA",
            "year": a,
        }
        for p in ("AGO", "ETH", "ZAF")
        for a in ("2015", "2020")
    ]


def test_o_valor_do_vencedor_fica_com_o_pais_que_o_reproduz():
    """D-02: −7910 com os seis inputs e sem país. Só os pontos da África do Sul
    reproduzem −7910."""
    estado = _estado()
    estado["tool_call_results"] = {"call_f": _PERDA_TRES}
    estado["cited_values"] = [
        {"placeholder": "v1", "value": -7910.0, "kind": "computed", "inputs": _seis_inputs()}
    ]
    [cited] = orchestrator._com_o_pais_que_o_valor_reproduz(estado)
    assert cited["country_code"] == "ZAF"
    assert {e["country_code"] for e in cited["inputs"]} == {"ZAF"}


def test_um_valor_que_nenhum_pais_reproduz_fica_como_esta():
    """Uma relação ENTRE países (o D-06) não é de nenhum deles."""
    estado = _estado()
    estado["tool_call_results"] = {"call_f": _PERDA_TRES}
    original = {"placeholder": "v1", "value": 12345.0, "kind": "computed", "inputs": _seis_inputs()}
    estado["cited_values"] = [original]
    assert orchestrator._com_o_pais_que_o_valor_reproduz(estado) == [original]


def test_em_frases_diferentes_sem_o_nome_escrito_o_primeiro_e_o_nome():
    """D-02, 1 em 10 depois do ADR 307: "{v1} had the largest drop. The change
    was {v2} hectares." — o nome da África do Sul não está em lado nenhum."""
    estado = _estado()
    estado["tool_call_results"] = {"call_f": _PERDA_TRES}
    estado["locale"] = "en"
    estado["final_answer"] = (
        "Between 2015 and 2020, {v1} had the largest drop in tree cover loss. "
        "The change was {v2} hectares."
    )
    estado["cited_values"] = [_zaf("v1"), _zaf("v2")]
    v1, v2 = orchestrator._com_o_nome_onde_o_numero_se_repete(estado)
    assert v1["field"] == "country_name" and v2["field"] == "value"


# --- a operação que o valor declarado escolhe (ADR 309) ---------------------


def test_a_operacao_que_reproduz_o_valor_declarado():
    """N-04: Portugal 27.391 → 36.087, declarado 8.696 — é uma `change`."""
    assert orchestrator._operacao_que_reproduz(8.695653, [27.391304, 36.086957], [2010, 2023]) == (
        "change"
    )


def test_um_valor_que_nenhuma_operacao_da_fica_sem_operacao():
    assert orchestrator._operacao_que_reproduz(5.0, [27.391304, 36.086957], [2010, 2023]) is None


def test_sem_operacao_declarada_as_contas_que_faltam_fazem_se_pela_que_reproduz():
    """O número que sai é o do servidor, não o declarado."""
    estado = _estado(operacao=None)
    estado["tool_call_results"] = {
        "call_f": {
            "bundles": [
                {
                    "country_code": "PRT",
                    "indicator_code": "SG.GEN.PARL.ZS",
                    "values": {"2010": 27.391304, "2023": 36.086957},
                }
            ]
        }
    }
    estado["cited_values"] = [
        {
            "placeholder": "v2",
            "value": 8.6956,
            "kind": "computed",
            "inputs": [
                {"country_code": "PRT", "indicator_code": "SG.GEN.PARL.ZS", "year": a}
                for a in ("2010", "2023")
            ],
        }
    ]
    [feita] = orchestrator._contas_que_faltam(estado).values()
    assert feita["operation"] == "change"
    assert feita["output"] == 36.086957 - 27.391304


# --- estreitar, e depois a conta que dá morada (ADR 311) --------------------


def _run_analysis_dos_tres() -> dict:
    return {
        "output": -7910.0,
        "code": "...",
        "inputs_used": [{**e, "value": 0.0} for e in _seis_inputs()],
    }


def test_uma_citacao_estreitada_ganha_a_sua_conta():
    """Sem a conta, a citação dos dois pontos da África do Sul deixava de casar
    com o `run_analysis` dos seis, e o marcador saía "—"."""
    from src.agents import value_refs

    estado = _estado(operacao=None)
    estado["tool_call_results"] = {"call_f": _PERDA_TRES, "call_ra": _run_analysis_dos_tres()}
    estado["cited_values"] = [
        {
            "placeholder": "v1",
            "value": -7910.0,
            "country_code": "ZAF",
            "kind": "computed",
            "inputs": _seis_inputs(),
        }
    ]
    estado["cited_values"] = orchestrator._com_o_pais_que_o_valor_reproduz(estado)
    novas = orchestrator._contas_que_faltam(estado)
    resultados = {**estado["tool_call_results"], **novas}
    _, valor = value_refs._matching_analysis(resultados, estado["cited_values"][0])
    assert valor == 62247.0 - 70157.0


def test_um_valor_declarado_errado_e_corrigido_pela_fonte():
    """D-02: o modelo declarou −79010; a fonte dá −7910. Nenhuma operação dá
    −79010, mas a `change` dos pontos reproduz o `run_analysis` do turno."""
    from src.agents import value_refs

    estado = _estado(operacao=None)
    estado["tool_call_results"] = {"call_f": _PERDA_TRES, "call_ra": _run_analysis_dos_tres()}
    estado["cited_values"] = [
        {
            "placeholder": "v2",
            "value": -79010.0,
            "country_code": "ZAF",
            "kind": "computed",
            "inputs": [e for e in _seis_inputs() if e["country_code"] == "ZAF"],
        }
    ]
    novas = orchestrator._contas_que_faltam(estado)
    resultados = {**estado["tool_call_results"], **novas}
    _, valor = value_refs._matching_analysis(resultados, estado["cited_values"][0])
    assert valor == -7910.0


def test_duas_quantidades_sobre_os_mesmos_pontos_ganham_duas_contas():
    """ADR 312, D-02: "fell by {v1} percent (a change of {v2} hectares)" — a
    percentagem e a diferença dos MESMOS pontos. As duas saíam −11.275."""
    from src.agents import value_refs

    zaf = [e for e in _seis_inputs() if e["country_code"] == "ZAF"]
    estado = _estado(operacao=None)
    estado["tool_call_results"] = {"call_f": _PERDA_TRES}
    estado["cited_values"] = [
        {
            "placeholder": "v1",
            "value": -11.2747,
            "country_code": "ZAF",
            "kind": "computed",
            "inputs": zaf,
        },
        {
            "placeholder": "v2",
            "value": -7910.0,
            "country_code": "ZAF",
            "kind": "computed",
            "inputs": zaf,
        },
    ]
    novas = orchestrator._contas_que_faltam(estado)
    resultados = {**estado["tool_call_results"], **novas}
    valores = [value_refs._matching_analysis(resultados, c)[1] for c in estado["cited_values"]]
    assert round(valores[0], 3) == -11.275
    assert valores[1] == -7910.0


# --- citações fora do texto (ADR 313) ---------------------------------------


def _g3() -> dict:
    """D-02, 1 em 10: um `v1` fora do texto, rótulo ZAF, moradas de Angola."""
    estado = _estado()
    estado["final_answer"] = "Angola {v2}, Ethiopia {v3}, South Africa {v4}. Answer: South Africa."
    agos = [e for e in _seis_inputs() if e["country_code"] == "AGO"]
    zafs = [e for e in _seis_inputs() if e["country_code"] == "ZAF"]
    estado["cited_values"] = [
        {"placeholder": "v2", "value": 86268.0, "country_code": "AGO", "inputs": agos},
        {"placeholder": "v4", "value": -7910.0, "country_code": "ZAF", "inputs": zafs},
        {"placeholder": "v1", "value": 86268.0, "country_code": "ZAF", "inputs": agos},
    ]
    return estado


def test_uma_citacao_fora_do_texto_sai():
    estado = _g3()
    estado["answer_selects"] = None
    assert [
        c["placeholder"] for c in orchestrator._sem_as_citacoes_que_o_texto_nao_usa(estado)
    ] == [
        "v2",
        "v4",
    ]


def test_a_escolha_fora_do_texto_passa_para_a_do_mesmo_pais_no_texto():
    estado = _g3()
    estado["answer_selects"] = "v1"
    estado["answer_selects"] = orchestrator._escolha_dentro_do_texto(estado)
    assert estado["answer_selects"] == "v4"
    assert "v1" not in [
        c["placeholder"] for c in orchestrator._sem_as_citacoes_que_o_texto_nao_usa(estado)
    ]


def test_a_escolha_fora_do_texto_sem_par_fica():
    """Sem citação do mesmo país no texto, a escolha é a única que diz qual foi."""
    estado = _g3()
    estado["final_answer"] = "Angola {v2}. Answer: South Africa."
    estado["answer_selects"] = "v1"
    assert orchestrator._escolha_dentro_do_texto(estado) == "v1"
    assert "v1" in [
        c["placeholder"] for c in orchestrator._sem_as_citacoes_que_o_texto_nao_usa(estado)
    ]


def test_com_duas_operacoes_no_turno_cada_citacao_diz_a_sua():
    """ADR 314, N-12: índice e variação já feitos (ADR 303), e os pontos
    percentuais (71.5 − 19.2 = 52.3) saíam "—"."""
    from src.agents import value_refs

    ken = [
        {"country_code": "KEN", "indicator_code": "EG.ELC.ACCS.ZS", "year": a}
        for a in ("2010", "2020")
    ]
    usados = [{**e, "value": v} for e, v in zip(ken, (19.2, 71.5), strict=True)]
    estado = _estado(operacao="index_to_base")
    estado["tool_call_results"] = {
        "call_f": {
            "bundles": [
                {
                    "country_code": "KEN",
                    "indicator_code": "EG.ELC.ACCS.ZS",
                    "values": {"2010": 19.2, "2020": 71.5},
                }
            ]
        },
        "t-pre-calc-0": {
            "output": 372.396,
            "code": "#",
            "operation": "index_to_base",
            "inputs_used": usados,
        },
        "t-pre-calc-var-0": {
            "output": 272.396,
            "code": "#",
            "operation": "percent_change",
            "inputs_used": usados,
        },
    }
    estado["cited_values"] = [
        {
            "placeholder": "v3",
            "value": 52.3,
            "country_code": "KEN",
            "kind": "computed",
            "inputs": ken,
        }
    ]
    novas = orchestrator._contas_que_faltam(estado)
    resultados = {**estado["tool_call_results"], **novas}
    _, valor = value_refs._matching_analysis(resultados, estado["cited_values"][0])
    assert round(valor, 6) == round(71.5 - 19.2, 6)


# --- o ano comum mais recente, quando a pergunta não nomeia ano (ADR 316) ----


def _bundle_d09(indicador: str, valores: dict) -> dict:
    return {"country_code": "POL", "indicator_code": indicador, "values": valores}


def test_sem_ano_na_pergunta_dois_indicadores_levam_o_ano_comum():
    """D-09: "quanto emite a Polónia por cada milhão de dólares de PIB?"."""
    estado = _estado(
        pergunta="Quanto emite a Polónia por cada milhão de dólares de PIB?",
        de=None,
        ate=None,
        operacao=None,
    )
    estado["tool_call_results"] = {
        "call_f": {"bundles": [_bundle_d09("GHG", {"2023": 1.0, "2024": 2.0})]}
    }
    agora = {"bundles": [_bundle_d09("GDP", {"2023": 3.0, "2024": 4.0, "2025": None})]}
    nota = orchestrator._com_a_nota_do_servidor(estado, agora)["server_note"]
    assert "2024" in nota


def test_um_indicador_so_leva_o_ano_mais_recente_de_cada_pais():
    """ADR 319, L-03: "qual é a taxa de desemprego da África do Sul?" respondida
    com 2023, com dados até 2025. Por país, não comum."""
    estado = _estado(
        pergunta="Qual é o desemprego da Polónia e da Hungria?", de=None, ate=None, operacao=None
    )
    estado["tool_call_results"] = {}
    agora = {
        "bundles": [
            _bundle_d09("SL", {"2023": 2.0, "2025": 2.1}),
            {"country_code": "HUN", "indicator_code": "SL", "values": {"2024": 4.0, "2025": None}},
        ]
    }
    nota = orchestrator._com_a_nota_do_servidor(estado, agora)["server_note"]
    assert "HUN 4.0 in 2024" in nota and "POL 2.1 in 2025" in nota
    # ADR 395: a nota diz o VALOR e como citá-lo, não só o ano.
    assert 'field "value"' in nota


def test_uma_pergunta_com_ano_nao_leva_a_nota():
    estado = _estado(
        pergunta="Quanto emitia a Polónia por milhão de dólares de PIB em 2020?",
        de=None,
        ate=None,
        operacao=None,
    )
    estado["tool_call_results"] = {
        "call_f": {"bundles": [_bundle_d09("GHG", {"2020": 1.0, "2024": 2.0})]}
    }
    agora = {"bundles": [_bundle_d09("GDP", {"2020": 3.0, "2024": 4.0})]}
    assert "server_note" not in orchestrator._com_a_nota_do_servidor(estado, agora)


def test_um_valor_calculado_nunca_passa_a_ano():
    """ADR 317, D-09: "no ano mais recente com dados comuns, são {v1} Mt", com
    v1 = emissões ÷ PIB de 2024. A palavra "ano" governa o marcador, mas o v1 é
    uma conta — saía "2024"."""
    estado = _estado_ano(
        "Quanto emite a Polónia por cada milhão de dólares de PIB?",
        "No ano mais recente com dados comuns, são {v1} Mt por milhão de US$.",
        [
            {
                "placeholder": "v1",
                "value": 0.000379,
                "country_code": "POL",
                "year": "2024",
                "field": "value",
                "kind": "computed",
                "inputs": [
                    {"country_code": "POL", "indicator_code": "GHG", "year": "2024"},
                    {"country_code": "POL", "indicator_code": "GDP", "year": "2024"},
                ],
            }
        ],
    )
    [cited] = orchestrator._com_o_ano_onde_ele_e_pedido(estado)
    assert cited["field"] == "value" and cited["value"] == 0.000379


def test_um_ano_sem_morada_herda_a_do_calculo():
    """ADR 317, D-09: "(ano {v2})" sem morada saía "(ano 0.000379)"."""
    entradas = [
        {
            "source_tool_call_id": "c1",
            "country_code": "POL",
            "indicator_code": "GHG",
            "year": "2024",
        },
        {
            "source_tool_call_id": "c2",
            "country_code": "POL",
            "indicator_code": "GDP",
            "year": "2024",
        },
    ]
    estado = _estado()
    estado["cited_values"] = [
        {"placeholder": "v1", "value": 0.000379, "kind": "computed", "inputs": entradas},
        {"placeholder": "v2", "value": 0.000379, "field": "year"},
    ]
    _, v2 = orchestrator._com_o_ano_do_calculo(estado)
    assert v2["year"] == "2024" and v2["country_code"] == "POL"


def test_dois_anos_nos_calculos_nao_dizem_qual():
    entradas = [
        {"country_code": "POL", "indicator_code": "GHG", "year": "2023"},
        {"country_code": "POL", "indicator_code": "GDP", "year": "2024"},
    ]
    estado = _estado()
    estado["cited_values"] = [
        {"placeholder": "v1", "value": 1.0, "kind": "computed", "inputs": entradas},
        {"placeholder": "v2", "value": 1.0, "field": "year"},
    ]
    assert "year" not in orchestrator._com_o_ano_do_calculo(estado)[1]


# --- a parte do ponto escolhida na frase (ADR 318) ---------------------------


def test_v1_year_e_v1_country_viram_copias_da_mesma_citacao():
    base = {
        "placeholder": "v1",
        "value": 9.418,
        "country_code": "FRA",
        "year": "2019",
        "field": "value",
    }
    texto, citados = orchestrator._com_as_partes_do_marcador(
        "{v1:country} had the lowest exposure in {v1:year}, at {v1}.", [base], "t"
    )
    assert texto == "{v1_country} had the lowest exposure in {v1_year}, at {v1}."
    por_nome = {c["placeholder"]: c for c in citados}
    assert por_nome["v1_country"]["field"] == "country_name"
    assert por_nome["v1_year"]["field"] == "year"
    assert por_nome["v1_year"]["country_code"] == "FRA" and por_nome["v1_year"]["year"] == "2019"
    assert por_nome["v1"]["field"] == "value"


def test_a_mesma_parte_duas_vezes_e_uma_copia_so():
    base = {"placeholder": "v1", "value": 1.0, "country_code": "FRA", "year": "2019"}
    _, citados = orchestrator._com_as_partes_do_marcador("{v1:year} … {v1:year}", [base], "t")
    assert [c["placeholder"] for c in citados] == ["v1", "v1_year"]


def test_a_parte_de_um_marcador_sem_citacao_fica_orfa():
    texto, citados = orchestrator._com_as_partes_do_marcador("in {v9:year}", [], "t")
    assert texto == "in {v9_year}" and citados == []


def test_o_ano_de_uma_variacao_e_o_ano_em_que_termina():
    """N-10: "between 2000 and {v1:year}", com v1 a variação 2000→2024."""
    base = {
        "placeholder": "v1",
        "value": -64.064,
        "country_code": "GHA",
        "kind": "computed",
        "inputs": [
            {"country_code": "GHA", "indicator_code": "SH.DYN.MORT", "year": "2000"},
            {"country_code": "GHA", "indicator_code": "SH.DYN.MORT", "year": "2024"},
        ],
    }
    _, citados = orchestrator._com_as_partes_do_marcador("between 2000 and {v1:year}", [base], "t")
    assert citados[1]["year"] == "2024"


def test_uma_especificacao_de_formato_vira_marcador_simples():
    """D-01 com a 1.39.0: "aumentaram {v1:.4f}%" chegava literal ao leitor."""
    base = {"placeholder": "v1", "value": 15.18, "country_code": "BRA"}
    texto, citados = orchestrator._com_as_partes_do_marcador(
        "aumentaram {v1:.4f}% e {v1:,} e em {v1:year}", [base], "t"
    )
    assert texto == "aumentaram {v1}% e {v1} e em {v1_year}"
    assert [c["placeholder"] for c in citados] == ["v1", "v1_year"]


def test_uma_variacao_mostra_os_dois_anos():
    """ "de {v1:start} a {v1:end}" — uma variação tem dois anos, e a frase pode
    precisar dos dois quando foi o servidor a decidi-los ("desde 2000")."""
    base = {
        "placeholder": "v1",
        "value": -64.064,
        "country_code": "GHA",
        "kind": "computed",
        "inputs": [
            {"country_code": "GHA", "indicator_code": "SH.DYN.MORT", "year": a}
            for a in ("2013", "2018")
        ],
    }
    texto, citados = orchestrator._com_as_partes_do_marcador(
        "caiu {v1}% de {v1:start} a {v1:end}", [base], "t"
    )
    assert texto == "caiu {v1}% de {v1_start} a {v1_end}"
    por_nome = {c["placeholder"]: c for c in citados}
    assert por_nome["v1_start"]["year"] == "2013" and por_nome["v1_start"]["field"] == "year"
    assert por_nome["v1_end"]["year"] == "2018"


def test_as_outras_partes_do_ponto_tambem_se_escolhem_na_frase():
    """ADR 319, M-14: "valores de {v1} até {v1}" — o primeiro e o último ano no
    mesmo marcador, porque o campo JSON só deixava escolher um."""
    base = {
        "placeholder": "v1",
        "value": 1990,
        "country_code": "BRA",
        "indicator_code": "AG.LND.FRST.ZS",
    }
    texto, citados = orchestrator._com_as_partes_do_marcador(
        "de {v1:first_year} até {v1:last_year}, em {v1:unit} ({v1:indicator})", [base], "t"
    )
    assert texto == "de {v1_first_year} até {v1_last_year}, em {v1_unit} ({v1_indicator})"
    campos = {c["placeholder"]: c.get("field") for c in citados}
    assert campos["v1_first_year"] == "first_year" and campos["v1_last_year"] == "last_year"
    assert campos["v1_unit"] == "unit" and campos["v1_indicator"] == "indicator_name"


# --- os valores das pontas, sinónimos e partes desconhecidas (ADR 322) -------


def _variacao_ita() -> dict:
    return {
        "placeholder": "v1",
        "value": 10.98,
        "country_code": "ITA",
        "kind": "computed",
        "inputs": [
            {
                "source_tool_call_id": "c",
                "country_code": "ITA",
                "indicator_code": "SG.GEN.PARL.ZS",
                "year": a,
            }
            for a in ("2023", "2010")
        ],
    }


def test_os_valores_das_pontas_apontam_para_os_inputs():
    """N-04: "(de {v2} em 2010 para {v3} em 2023)" com v2 e v3 nunca citados."""
    texto, citados = orchestrator._com_as_partes_do_marcador(
        "aumento de {v1} (de {v1:start_value} em {v1:start} para {v1:end_value} em {v1:end})",
        [_variacao_ita()],
        "t",
    )
    assert "{v1_start_value}" in texto and "{v1_end_value}" in texto
    por_nome = {c["placeholder"]: c for c in citados}
    assert por_nome["v1_start_value"]["year"] == "2010"
    assert por_nome["v1_start_value"]["kind"] == "measured"
    assert "inputs" not in por_nome["v1_start_value"]
    assert por_nome["v1_end_value"]["year"] == "2023"


def test_uma_diferenca_entre_paises_nao_tem_ponta():
    """Dois pontos no mesmo ano: não há "início" para escolher."""
    pai = {
        "placeholder": "v1",
        "value": 12.5,
        "kind": "computed",
        "inputs": [
            {"country_code": "CHL", "indicator_code": "X", "year": "2019"},
            {"country_code": "BOL", "indicator_code": "X", "year": "2019"},
        ],
    }
    _, citados = orchestrator._com_as_partes_do_marcador("{v1:start_value}", [pai], "t")
    assert [c["placeholder"] for c in citados] == ["v1"]


def test_sinonimos_na_lingua_da_resposta():
    base = {"placeholder": "v1", "value": 1.0, "country_code": "BRA", "year": "2016"}
    texto, citados = orchestrator._com_as_partes_do_marcador(
        "em {v1:ano}, no {v1:país}, de {v1:Início}", [base], "t"
    )
    assert texto == "em {v1_year}, no {v1_country}, de {v1_start}"


def test_uma_parte_desconhecida_mostra_o_valor_e_regista_se(caplog):
    base = {"placeholder": "v1", "value": 1.0, "country_code": "BRA", "year": "2016"}
    with caplog.at_level("WARNING"):
        texto, _ = orchestrator._com_as_partes_do_marcador("em {v1:mes}", [base], "t")
    assert texto == "em {v1}"
    assert any(r.message == "placeholder_part_unknown" for r in caplog.records)


def test_um_formato_cai_sem_registo(caplog):
    base = {"placeholder": "v1", "value": 1.0}
    with caplog.at_level("WARNING"):
        texto, _ = orchestrator._com_as_partes_do_marcador("{v1:.4f}", [base], "t")
    assert texto == "{v1}"
    assert not any(r.message == "placeholder_part_unknown" for r in caplog.records)


def test_as_copias_de_ano_e_pais_refazem_se_do_pai_corrigido():
    """ADR 322, N-04: "foi na {v1:country} … em {v1:start} … em {v1:end}" com o
    pai um `run_analysis` sem país — saía "foi na — … em — … em —"."""
    entradas = [
        {"source_tool_call_id": "c", "country_code": p, "indicator_code": "X", "year": a}
        for p in ("PRT", "ITA")
        for a in ("2010", "2023")
    ]
    pai = {"placeholder": "v1", "value": 10.98, "kind": "computed", "inputs": entradas}
    _, citados = orchestrator._com_as_partes_do_marcador(
        "{v1:country} subiu {v1} de {v1:start} a {v1:end}", [pai], "t"
    )
    # O servidor atribui depois o país ao pai (ADR 308), e estreita os inputs.
    citados[0] = {**citados[0], "country_code": "ITA", "inputs": entradas[2:]}
    estado = _estado()
    estado["cited_values"] = citados
    refeitos = {c["placeholder"]: c for c in orchestrator._com_as_partes_refeitas(estado)}
    assert refeitos["v1_country"]["country_code"] == "ITA"
    assert refeitos["v1_country"]["field"] == "country_name"
    assert refeitos["v1_start"]["year"] == "2010" and refeitos["v1_start"]["kind"] == "measured"
    assert refeitos["v1_end"]["year"] == "2023" and "inputs" not in refeitos["v1_end"]


def test_o_ultimo_ano_de_um_calculo_e_o_ano_da_ponta_e_nao_o_valor():
    """ADR 366, HD-11: "entre o Egito e Marrocos em {v1:last_year}" sobre um
    `gap` saía "em 16.552" — a cópia apontava para o resultado da conta."""
    entradas = [
        {"source_tool_call_id": "c", "country_code": p, "indicator_code": "X", "year": "2024"}
        for p in ("EGY", "MAR")
    ]
    pai = {"placeholder": "v1", "value": 16.55, "kind": "computed", "inputs": entradas}
    _, citados = orchestrator._com_as_partes_do_marcador(
        "em {v1:last_year} separa-os {v1}", [pai], "t"
    )
    estado = _estado()
    estado["cited_values"] = citados
    refeitos = {c["placeholder"]: c for c in orchestrator._com_as_partes_refeitas(estado)}
    copia = next(c for nome, c in refeitos.items() if nome != "v1")
    assert copia["kind"] == "measured"
    assert copia["field"] == "year" and copia["year"] == "2024"


def test_sem_o_pai_no_texto_a_copia_usa_a_fotografia():
    entradas = [{"country_code": "ITA", "indicator_code": "X", "year": a} for a in ("2010", "2023")]
    pai = {
        "placeholder": "v1",
        "value": 10.98,
        "country_code": "ITA",
        "kind": "computed",
        "inputs": entradas,
    }
    _, citados = orchestrator._com_as_partes_do_marcador("foi a {v1:country}", [pai], "t")
    estado = _estado()
    estado["cited_values"] = [c for c in citados if c["placeholder"] != "v1"]
    [copia] = orchestrator._com_as_partes_refeitas(estado)
    assert copia["country_code"] == "ITA" and copia["kind"] == "measured"


def test_um_input_pedido_por_indice_vira_a_ponta_certa():
    """N-04: "(de {v1_inputs[0]:value}% em {v1_inputs[0]:year} para
    {v1_inputs[1]:value}% em {v1_inputs[1]:year})" chegava literal."""
    texto, citados = orchestrator._com_as_partes_do_marcador(
        "de {v1_inputs[0]:value}% em {v1_inputs[0]:year} "
        "para {v1_inputs[1]:value}% em {v1_inputs[1]:year}",
        [_variacao_ita()],
        "t",
    )
    # _variacao_ita lista 2023 PRIMEIRO: o índice 0 é a ponta final.
    assert texto == "de {v1_end_value}% em {v1_end} para {v1_start_value}% em {v1_start}"
    assert {c["placeholder"] for c in citados} >= {"v1_end_value", "v1_start_value"}


def test_nada_com_cara_de_marcador_chega_literal():
    texto, _ = orchestrator._com_as_partes_do_marcador("o valor {v1.total} e {v2-x}", [], "t")
    assert "{v1.total}" not in texto and "{v2-x}" not in texto
    assert "{v1_total}" in texto and "{v2_x}" in texto


def test_chavetas_legitimas_na_prosa_ficam():
    texto, _ = orchestrator._com_as_partes_do_marcador("o conjunto {Portugal, Espanha}", [], "t")
    assert texto == "o conjunto {Portugal, Espanha}"


def test_orfaos_colados_ao_ano_de_uma_ponta_viram_essa_ponta():
    """N-04, 1 em 3: "aumento de {v1} pontos (de {v2} em 2010 para {v3} em
    2023)" com v2 e v3 nunca citados."""
    texto, citados = orchestrator._com_as_partes_do_marcador(
        "Aumento de {v1} pontos (de {v2}% em 2010 para {v3}% em 2023).", [_variacao_ita()], "t"
    )
    assert (
        texto
        == "Aumento de {v1} pontos (de {v1_start_value}% em 2010 para {v1_end_value}% em 2023)."
    )
    assert {c["placeholder"] for c in citados} == {"v1", "v1_start_value", "v1_end_value"}


def test_um_orfao_junto_de_um_ano_que_nao_e_ponta_fica():
    texto, _ = orchestrator._com_as_partes_do_marcador(
        "Aumento de {v1} pontos ({v2} em 2015).", [_variacao_ita()], "t"
    )
    assert "{v2}" in texto


# --- o fetch que o servidor pode montar sozinho (ADR 325) --------------------


def _com_resolucoes(estado: dict, indicadores: list[dict], paises: list[dict]) -> dict:
    estado["tool_call_results"] = {
        "c-resolve_indicators_in_question": {"mentions": indicadores},
        "c-resolve_countries_in_question": {"mentions": paises},
    }
    return estado


def _confiante(codigo: str) -> dict:
    return {"phrase": codigo, "confident": True, "candidates": [{"code": codigo}]}


def test_tudo_resolvido_com_janela_o_servidor_monta_o_fetch():
    estado = _com_resolucoes(_estado(), [_confiante("EN.GHG.ALL.MT.CE.AR5")], [_confiante("BRA")])
    chamada = orchestrator._fetch_antecipado(estado)
    assert chamada["name"] == "fetch_indicator_data"
    assert chamada["arguments"] == {
        "indicator_code": "EN.GHG.ALL.MT.CE.AR5",
        "country_codes": ["BRA"],
        "year_range_start": 2010,
        "year_range_end": 2022,
    }


def test_sem_janela_busca_a_serie_inteira():
    estado = _com_resolucoes(
        _estado(de=None, ate=None, operacao=None),
        [_confiante("SL.UEM.TOTL.ZS")],
        [_confiante("ZAF")],
    )
    assert "year_range_start" not in orchestrator._fetch_antecipado(estado)["arguments"]


def test_um_indicador_ambiguo_fica_para_a_clarificacao():
    ambiguo = {
        "phrase": "emissões",
        "confident": False,
        "candidates": [{"code": "A"}, {"code": "B"}],
    }
    estado = _com_resolucoes(_estado(), [ambiguo], [_confiante("BRA")])
    assert orchestrator._fetch_antecipado(estado) is None


def test_uma_regiao_fica_para_o_modelo():
    regiao = {
        "phrase": "Small States",
        "confident": False,
        "is_region": True,
        "candidates": [{"code": "SST"}],
    }
    estado = _com_resolucoes(_estado(), [_confiante("AG.LND.FRST.ZS")], [regiao])
    assert orchestrator._fetch_antecipado(estado) is None


def test_uma_pergunta_sobre_qual_indicador_fica_para_o_modelo():
    estado = _com_resolucoes(_estado(), [_confiante("SI.POV.DDAY")], [_confiante("ETH")])
    intent = estado["rewritten"].intents[0].model_copy(update={"asks_which_indicator": True})
    estado["rewritten"] = estado["rewritten"].model_copy(update={"intents": [intent]})
    assert orchestrator._fetch_antecipado(estado) is None


def test_depois_de_um_fetch_nao_se_antecipa_outro():
    estado = _com_resolucoes(_estado(), [_confiante("EN.GHG.ALL.MT.CE.AR5")], [_confiante("BRA")])
    estado["messages"] = [
        *estado["messages"],
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "f1",
                    "type": "function",
                    "function": {"name": "fetch_indicator_data", "arguments": "{}"},
                }
            ],
        },
    ]
    assert orchestrator._fetch_antecipado(estado) is None


def test_um_ano_so_pede_se_como_year():
    estado = _com_resolucoes(
        _estado(de="2023", ate="2023"), [_confiante("AG.LND.FRST.ZS")], [_confiante("BRA")]
    )
    argumentos = orchestrator._fetch_antecipado(estado)["arguments"]
    assert argumentos["year"] == 2023 and "year_range_start" not in argumentos


# --- "qual destes teve a maior queda/aumento", decidido pelo servidor (ADR 326) --


def _qual_destes(valores: dict[str, dict[str, float]], criterio: str = "largest_decrease") -> dict:
    nomes = {"AGO": "Angola", "ETH": "Ethiopia", "ZAF": "South Africa"}
    estado = _estado(
        pergunta="Which of these had the largest drop between 2015 and 2020?",
        operacao=None,
        de="2015",
        ate="2020",
        paises=tuple(nomes[p] for p in valores),
        fetch={
            "bundles": [
                {"country_code": p, "indicator_code": "AG.LND.FRLS.HA", "values": v}
                for p, v in valores.items()
            ]
        },
    )
    intent = estado["rewritten"].intents[0].model_copy(update={"selection_criterion": criterio})
    estado["rewritten"] = estado["rewritten"].model_copy(update={"intents": [intent]})
    return estado


def test_as_duas_leituras_concordam_e_o_servidor_faz_a_conta():
    """D-02: em hectares e em percentagem, a maior queda é da África do Sul."""
    estado = _qual_destes(
        {
            "AGO": {"2015": 161711.0, "2020": 247979.0},
            "ETH": {"2015": 10276.0, "2020": 17981.0},
            "ZAF": {"2015": 70157.0, "2020": 62247.0},
        }
    )
    assert orchestrator._operacao_da_escolha(estado) == "difference"
    chamada = orchestrator._calculo_determinista(estado)
    assert chamada is not None and chamada["arguments"]["operation"] == "change"


def test_as_duas_leituras_discordam_e_fica_para_o_modelo():
    """A cai 50 (−50%), E cai 100 (−10%): em unidades ganha E, em percentagem A."""
    estado = _qual_destes(
        {"AGO": {"2015": 100.0, "2020": 50.0}, "ETH": {"2015": 1000.0, "2020": 900.0}}
    )
    assert orchestrator._operacao_da_escolha(estado) is None
    assert orchestrator._calculo_determinista(estado) is None


def _extremo(pergunta: str, paises: tuple, de, ate, bundles: list[dict], criterio: str) -> dict:
    estado = _estado(pergunta=pergunta, operacao=None, de=de, ate=ate, paises=paises, fetch=None)
    intent = estado["rewritten"].intents[0].model_copy(update={"selection_criterion": criterio})
    estado["rewritten"] = estado["rewritten"].model_copy(update={"intents": [intent]})
    return orchestrator._com_o_extremo(estado, {"bundles": bundles})


def test_o_mais_baixo_entre_paises_num_ano():
    """N-09: "Which had the lowest … in 2019: France, Poland or Italy?"."""
    lido = _extremo(
        "Which had the lowest PM2.5 in 2019: France, Poland or Italy?",
        ("France", "Poland", "Italy"),
        "2019",
        "2019",
        [
            {"country_code": "FRA", "values": {"2019": 9.4}},
            {"country_code": "POL", "values": {"2019": 18.1}},
            {"country_code": "ITA", "values": {"2019": 15.0}},
        ],
        "lowest",
    )
    assert "the lowest value is FRA" in lido["server_reading"]


def test_o_ano_mais_alto_de_uma_serie():
    """N-07: "In which year did Brazil record its highest tree cover loss?"."""
    lido = _extremo(
        "In which year did Brazil record its highest tree cover loss?",
        ("Brazil",),
        None,
        None,
        [{"country_code": "BRA", "values": {"2015": 3.0, "2016": 5.4, "2017": 4.5}}],
        "highest",
    )
    assert "the highest value is 2016" in lido["server_reading"]


def test_um_empate_nao_elege_ninguem():
    lido = _extremo(
        "Which year was highest?",
        ("Brazil",),
        None,
        None,
        [{"country_code": "BRA", "values": {"2015": 5.0, "2016": 5.0}}],
        "highest",
    )
    assert "server_reading" not in lido


def test_um_indicador_escolhido_numa_clarificacao_esta_resolvido():
    """ADR 327, D-02/N-07: "tree cover loss" passava por clarificação, e o fetch
    ficava para o modelo com o código já escolhido."""
    import json

    ambiguo = {
        "phrase": "tree cover loss",
        "confident": False,
        "candidates": [{"code": "AG.LND.FRLS.HA"}, {"code": "AG.LND.PFLS.HA"}],
    }
    estado = _com_resolucoes(_estado(), [ambiguo], [_confiante("BRA")])
    assert orchestrator._fetch_antecipado(estado) is None
    estado["messages"] = [
        *estado["messages"],
        {
            "role": "tool",
            "tool_call_id": "clar",
            "content": json.dumps({"chosen_value": "AG.LND.FRLS.HA"}),
        },
    ]
    assert orchestrator._fetch_antecipado(estado)["arguments"]["indicator_code"] == "AG.LND.FRLS.HA"


def test_dois_indicadores_um_fetch_do_servidor_cada():
    """ADR 327, D-12: "emissões E área florestal do Brasil" — a regra desistia
    com dois indicadores e as duas buscas ficavam para o modelo."""
    import json

    ghg = {**_confiante("EN.GHG.ALL.MT.CE.AR5"), "request": 1}
    floresta = {**_confiante("AG.LND.FRST.ZS"), "request": 2}
    estado = _com_resolucoes(_estado(), [ghg, floresta], [_confiante("BRA")])
    primeiro = orchestrator._fetch_antecipado(estado)
    assert primeiro["arguments"]["indicator_code"] == "EN.GHG.ALL.MT.CE.AR5"

    estado["messages"] = [
        *estado["messages"],
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": primeiro["id"],
                    "type": "function",
                    "function": {
                        "name": "fetch_indicator_data",
                        "arguments": json.dumps(primeiro["arguments"]),
                    },
                }
            ],
        },
    ]
    segundo = orchestrator._fetch_antecipado(estado)
    assert segundo["arguments"]["indicator_code"] == "AG.LND.FRST.ZS"
    assert segundo["id"] != primeiro["id"]

    estado["messages"] = [
        *estado["messages"],
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": segundo["id"],
                    "type": "function",
                    "function": {
                        "name": "fetch_indicator_data",
                        "arguments": json.dumps(segundo["arguments"]),
                    },
                }
            ],
        },
    ]
    assert orchestrator._fetch_antecipado(estado) is None


@pytest.mark.asyncio
async def test_opcoes_ja_traduzidas_nao_chamam_o_modelo():
    """ADR 328: a tradução das opções é só para mostrar e os nomes do catálogo
    não mudam — 3,2 s de mediana numa clarificação, sempre a mesma."""
    guardadas = {
        "AG.LND.FRLS.HA": {"name": "Perda de cobertura arbórea", "description": "hectares"}
    }
    chamada = AsyncMock()
    with (
        patch.object(orchestrator, "_traducoes_guardadas", AsyncMock(return_value=guardadas)),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
        patch("src.tools.llm.complete", chamada),
    ):
        traduzidas, tokens, ok = await orchestrator._translate_indicator_options(
            [{"code": "AG.LND.FRLS.HA", "name": "Tree Cover Loss", "description": "ha"}], "pt", "t"
        )
    chamada.assert_not_awaited()
    assert traduzidas[0]["name"] == "Perda de cobertura arbórea" and tokens == 0 and ok


def test_o_hash_muda_quando_o_catalogo_muda_o_texto():
    """ADR 328: o Banco Mundial a renomear um indicador traduz de novo, sozinho."""
    antes = {"code": "X", "name": "Tree Cover Loss", "description": "hectares"}
    depois = {**antes, "name": "Tree cover loss (hectares)"}
    assert orchestrator._hash_do_texto(antes) == orchestrator._hash_do_texto(dict(antes))
    assert orchestrator._hash_do_texto(antes) != orchestrator._hash_do_texto(depois)


def test_o_compute_diz_a_unidade_do_resultado():
    """ADR 330: a unidade de uma conta deriva da operação e do nome do indicador."""
    resultados = {
        "call_f": {
            "indicator_code": "EG.FEC.RNEW.ZS",
            "indicator_name": "Renewable energy consumption (% of total final energy consumption)",
            "bundles": [],
        }
    }
    entradas = [
        {"indicator_code": "EG.FEC.RNEW.ZS", "country_code": "PRT", "year": a}
        for a in ("2005", "2020")
    ]
    from src.agents import tools_registry

    assert tools_registry.unidade_do_calculo(resultados, "change", entradas) == "percentage points"
    assert tools_registry.unidade_do_calculo(resultados, "percent_change", entradas) == "%"


def test_com_o_nome_escrito_a_reformulacao_na_mesma_frase_fica():
    """ADR 331, D-05: "foi de {v1} (ou seja, cerca de {v2}%) … Cabo Verde" — com
    o nome escrito, nenhum marcador é o nome; saía "foi de Cabo Verde (…)"."""
    estado = _estado()
    estado["tool_call_results"] = {"call_f": _PERDA_TRES}
    estado["locale"] = "en"
    estado["final_answer"] = "It fell by {v1} (that is, about {v2}) in South Africa."
    estado["cited_values"] = [_zaf("v1"), _zaf("v2")]
    assert all(
        c["field"] == "value" for c in orchestrator._com_o_nome_onde_o_numero_se_repete(estado)
    )


# ADR 337 — o ponto mais recente quando a pergunta não pede outro.
_TAXA_ZAF = {
    "tool_call_id": "call_fetch",
    "bundles": [
        {
            "country_code": "ZAF",
            "indicator_code": "SL.TLF.CACT.FM.ZS",
            "values": {"2022": 78.0, "2023": 79.81, "2024": 80.6, "2025": 80.79},
        }
    ],
}


def _estado_l08(resposta: str, citados: list[dict], **kw) -> dict:
    pergunta = kw.pop(
        "pergunta", "Quel est le taux de participation des femmes en Afrique du Sud ?"
    )
    estado = _estado(
        pergunta=pergunta,
        operacao=kw.pop("operacao", None),
        de=None,
        ate=None,
        paises=("South Africa",),
        fetch=_TAXA_ZAF,
    )
    estado["final_answer"] = resposta
    estado["cited_values"] = citados
    return estado


def _zaf_l08(ano: str, campo: str = "value", placeholder: str = "v1", **extra) -> dict:
    valores = _TAXA_ZAF["bundles"][0]["values"]
    return {
        "placeholder": placeholder,
        "value": float(ano) if campo == "year" else valores[ano],
        "country_code": "ZAF",
        "indicator_code": "SL.TLF.CACT.FM.ZS",
        "year": ano,
        "field": campo,
        "kind": "measured",
        **extra,
    }


def test_um_ponto_antigo_sem_ano_pedido_passa_ao_mais_recente():
    """L-08 ao vivo: citou 2024 com a série a ir a 2025 e a nota a dizê-lo."""
    copia_do_ano = {**_zaf_l08("2024", "year", "v1_year")}
    del copia_do_ano["indicator_code"]
    estado = _estado_l08("Le taux est {v1} en {v1_year}.", [_zaf_l08("2024"), copia_do_ano])
    v1, ano = orchestrator._com_o_ano_mais_recente(estado)
    assert (v1["year"], v1["value"]) == ("2025", 80.79)
    assert (ano["year"], ano["value"]) == ("2025", 2025.0)


def test_o_ano_escrito_na_frase_nao_e_trocado():
    estado = _estado_l08("Le taux est {v1} en 2024.", [_zaf_l08("2024")])
    assert orchestrator._com_o_ano_mais_recente(estado)[0]["year"] == "2024"


def test_uma_pergunta_com_ano_ou_que_pede_o_ano_fica():
    for pergunta in ("Quel était le taux en 2024 ?", "En quelle année le taux était-il de 80 ?"):
        estado = _estado_l08("{v1}", [_zaf_l08("2024")], pergunta=pergunta)
        assert orchestrator._com_o_ano_mais_recente(estado)[0]["year"] == "2024"


def test_uma_evolucao_ou_um_extremo_ou_uma_operacao_ficam():
    # Dois pontos da série: uma evolução.
    dois = orchestrator._com_o_ano_mais_recente(
        _estado_l08("de {v1} a {v2}", [_zaf_l08("2023"), _zaf_l08("2024", placeholder="v2")])
    )
    assert [c["year"] for c in dois] == ["2023", "2024"]
    # 2022 é o mínimo: "o mais baixo" é a resposta, não um atraso.
    assert (
        orchestrator._com_o_ano_mais_recente(_estado_l08("{v1}", [_zaf_l08("2022")]))[0]["year"]
        == "2022"
    )
    # O Contextualizador leu uma operação.
    estado = _estado_l08("{v1}", [_zaf_l08("2024")], operacao="max")
    assert orchestrator._com_o_ano_mais_recente(estado)[0]["year"] == "2024"


def _estado_extremo(criterio, paises=("Chile",)):
    estado = _estado(
        pergunta="¿En qué año fue mayor la producción de electricidad renovable en Chile?",
        de=None,
        ate=None,
        operacao=None,
        paises=paises,
    )
    estado["rewritten"].intents[0].selection_criterion = criterio
    estado["tool_call_results"] = {}
    return estado


def test_o_ano_do_maximo_de_um_pais_e_o_da_serie_inteira_nao_o_mais_recente():
    """ADR 399, HD-20: a nota do ano mais recente dizia "CHL 48.08 in 2021" a uma
    pergunta "em que ano foi mais alto", e o modelo respondia 2021; é 1992."""
    agora = {"bundles": [_bundle_d09("REN", {"1992": 82.69, "2010": 35.0, "2021": 48.08})]}
    nota = orchestrator._com_a_nota_do_servidor(_estado_extremo("highest"), agora)["server_note"]
    assert "82.69 in 1992" in nota
    assert "most recent value" not in nota


def test_o_minimo_tambem():
    agora = {"bundles": [_bundle_d09("REN", {"1992": 82.69, "2010": 35.0, "2021": 48.08})]}
    nota = orchestrator._com_a_nota_do_servidor(_estado_extremo("lowest"), agora)["server_note"]
    assert "35.0 in 2010" in nota


def test_com_varios_paises_continua_a_ser_o_mais_recente_de_cada_um():
    """HD2-19: "qual tem a fertilidade mais alta" compara PAÍSES no ano mais recente."""
    estado = _estado_extremo("highest", paises=("Egypt", "Tunisia"))
    agora = {
        "bundles": [
            {"country_code": "EGY", "indicator_code": "F", "values": {"2010": 3.4, "2024": 2.7}},
            {"country_code": "TUN", "indicator_code": "F", "values": {"2010": 2.0, "2024": 1.6}},
        ]
    }
    nota = orchestrator._com_a_nota_do_servidor(estado, agora)["server_note"]
    assert "most recent value" in nota


# --- o "por habitante" simples, feito pelo servidor (ADR 425) -------------------

_METANO = {
    "tool_call_id": "call_fetch",
    "indicator_code": "EN.GHG.CH4.MT.CE.AR5",
    "indicator_name": "Methane (CH4) emissions (total) excluding LULUCF (Mt CO2e)",
    "bundles": [{"country_code": "PRT", "values": {"2020": 11.5, "2021": 11.3}}],
}
_POPULACAO = {
    "indicator_code": "SP.POP.TOTL",
    "indicator_name": "Population, total",
    "role": "denominator",
    "bundles": [{"country_code": "PRT", "values": {"2020": 10297081.0, "2021": 10361831.0}}],
}


def _chamada(id_, nome, argumentos):
    import json

    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": id_,
                "type": "function",
                "function": {"name": nome, "arguments": json.dumps(argumentos)},
            }
        ],
    }


def _estado_por_habitante(paises=("Portugal",)):
    estado = _estado(
        pergunta="Quais foram as emissões de metano de Portugal por habitante em 2020?",
        operacao=None,
        de="2020",
        ate="2020",
        paises=paises,
        fetch=_METANO,
    )
    estado["rewritten"] = estado["rewritten"].model_copy(
        update={
            "standalone_question_en": "What were Portugal's methane emissions per person in 2020?"
        }
    )
    estado["messages"] = [
        *estado["messages"],
        _chamada("call_fetch", "fetch_indicator_data", {"indicator_code": "X", "year": 2020}),
    ]
    return estado


def test_o_servidor_busca_o_divisor_de_um_por_habitante_simples():
    """Era uma ida ao modelo (1,8 s) só para seguir a nota do ADR 369."""
    forcada = orchestrator._normalizacao_do_servidor(_estado_por_habitante())
    assert forcada["name"] == "fetch_denominator"
    assert forcada["arguments"] == {
        "indicator_code": "SP.POP.TOTL",
        "country_codes": ["PRT"],
        "year": 2020,
    }


def test_com_o_divisor_o_servidor_pede_a_divisao_sem_codigo():
    estado = _estado_por_habitante()
    estado["messages"] = [
        *estado["messages"],
        _chamada("call_den", "fetch_denominator", {"indicator_code": "SP.POP.TOTL"}),
    ]
    estado["tool_call_results"] = {**estado["tool_call_results"], "call_den": _POPULACAO}
    forcada = orchestrator._normalizacao_do_servidor(estado)
    assert forcada["name"] == "run_analysis"
    assert forcada["arguments"]["source_tool_call_id"] == "call_fetch"
    assert forcada["arguments"]["divisor_tool_call_id"] == "call_den"
    assert forcada["arguments"]["server_ratio"] is True
    assert forcada["arguments"]["server_ratio_year"] == "2020"

    estado["messages"] = [*estado["messages"], _chamada("call_ra", "run_analysis", {})]
    assert orchestrator._normalizacao_do_servidor(estado) is None


def test_um_por_habitante_com_outra_conta_fica_com_o_modelo():
    estado = _estado_por_habitante()
    estado["rewritten"].intents[0].operation = "percent_change"
    assert orchestrator._normalizacao_do_servidor(estado) is None


def test_a_distancia_entre_dois_paises_nao_se_aplica_a_um_por_habitante():
    estado = _estado_por_habitante(paises=("Portugal", "Spain"))
    assert orchestrator._distancia_entre_dois_paises(estado) is None


def test_a_divisao_do_servidor_sai_em_toneladas_por_pessoa_no_ano_pedido():
    from src.agents import tools_registry

    dados = tools_registry._alinhar_para_normalizacao(_METANO, _POPULACAO)
    feita = tools_registry._razao_do_servidor(dados, "2020")
    assert feita["output"] == pytest.approx(11.5e6 / 10297081.0)
    assert feita["unit"].startswith("tonnes")
    assert feita["computed_by"] == "server"
    assert feita["code"] == ""
    # Um ano que uma das séries não tem: corre o sandbox.
    assert tools_registry._razao_do_servidor(dados, "2019") is None


# --- a língua da resposta ao lado dos dados (uso real, 2026-12-09) ---


def _estado_na_lingua(codigo):
    from types import SimpleNamespace

    return {"locale": codigo, "rewritten": SimpleNamespace(language=codigo)}


def test_a_data_result_says_the_answer_language_when_it_is_not_english():
    saida = orchestrator._com_a_lingua_da_resposta(
        _estado_na_lingua("pt"), {"name": "fetch_indicator_data"}, {"bundles": []}
    )

    assert saida["answer_language"] == "Portuguese"
    assert "unsupported_parts" in saida["language_note"]
    assert "indicator names" in saida["language_note"]


def test_an_english_answer_gets_no_language_note():
    conteudo = {"bundles": []}
    saida = orchestrator._com_a_lingua_da_resposta(
        _estado_na_lingua("en"), {"name": "fetch_indicator_data"}, conteudo
    )

    assert saida == conteudo


def test_the_language_note_is_only_for_tools_that_carry_catalog_names():
    conteudo = {"mentions": []}
    saida = orchestrator._com_a_lingua_da_resposta(
        _estado_na_lingua("pt"), {"name": "resolve_countries_in_question"}, conteudo
    )

    assert saida == conteudo


def test_an_error_result_gets_no_language_note():
    erro = {"error": "api_timeout"}
    saida = orchestrator._com_a_lingua_da_resposta(
        _estado_na_lingua("pt"), {"name": "fetch_indicator_data"}, erro
    )

    assert saida == erro


# --- uma operação por pedido (ADR 443) --------------------------------------


def _estado_dois_pedidos() -> dict:
    """ "% change in Kenya's… and the difference in Ghana's…": cada pedido com a
    sua operação e o seu país."""
    pergunta = "Percentage change in Kenya's and difference in Ghana's access to electricity"
    estado = _estado(pergunta=pergunta, paises=("Kenya", "Ghana"))
    estado["rewritten"] = RewrittenQuestion(
        standalone_question=pergunta,
        used_history=False,
        confidence=1.0,
        language="en",
        intents=[
            QuestionIntent(
                text="Kenya",
                in_scope=True,
                indicator="access to electricity",
                countries=["Kenya"],
                operation="percent_change",
                year_from="2010",
                year_to="2020",
            ),
            QuestionIntent(
                text="Ghana",
                in_scope=True,
                indicator="access to electricity",
                countries=["Ghana"],
                operation="difference",
                year_from="2010",
                year_to="2020",
            ),
        ],
    )
    estado["tool_call_results"] = {
        "c-resolve_countries_in_question": {
            "mentions": [
                {
                    "phrase": "Kenya",
                    "request": 1,
                    "confident": True,
                    "candidates": [{"code": "KEN"}],
                },
                {
                    "phrase": "Ghana",
                    "request": 2,
                    "confident": True,
                    "candidates": [{"code": "GHA"}],
                },
            ]
        },
        "call_fetch": {
            "tool_call_id": "call_fetch",
            "bundles": [
                {
                    "country_code": "KEN",
                    "indicator_code": "EG.ELC.ACCS.ZS",
                    "values": {"2010": 19.2, "2020": 71.5},
                },
                {
                    "country_code": "GHA",
                    "indicator_code": "EG.ELC.ACCS.ZS",
                    "values": {"2010": 64.2, "2020": 85.4},
                },
            ],
        },
    }
    return estado


def test_each_request_gets_its_own_operation():
    estado = _estado_dois_pedidos()
    with patch.dict("os.environ", _env()):
        assert orchestrator._operacao_por_pais(estado) == {
            "KEN": "percent_change",
            "GHA": "difference",
        }
        primeira = orchestrator._calculo_determinista(estado)
    assert primeira["name"] == "compute"
    assert primeira["arguments"]["operation"] == "percent_change"
    assert {i["country_code"] for i in primeira["arguments"]["inputs"]} == {"KEN"}


def test_the_same_country_with_two_operations_is_left_to_the_model():
    estado = _estado_dois_pedidos()
    estado["tool_call_results"]["c-resolve_countries_in_question"]["mentions"][1]["candidates"] = [
        {"code": "KEN"}
    ]
    assert orchestrator._operacao_por_pais(estado) is None


def test_two_requests_naming_the_same_indicator_are_fetched_together():
    """ADR 444: a frase repetida resolve-se ligada ao pedido 1, e o Gana (pedido
    2) ficava para uma ida ao modelo a meio das contas."""
    estado = _estado_dois_pedidos()
    estado = _com_resolucoes(
        estado,
        [{**_confiante("EG.ELC.ACCS.ZS"), "request": 1}],
        [
            {**_confiante("KEN"), "request": 1},
            {**_confiante("GHA"), "request": 2},
        ],
    )
    estado["rewritten"].intents[0].indicator_en = "access to electricity"
    estado["rewritten"].intents[1].indicator_en = "access to electricity"
    chamada = orchestrator._fetch_antecipado(estado)
    assert chamada["arguments"]["country_codes"] == ["KEN", "GHA"]


@pytest.mark.parametrize(
    ("nome", "total"),
    [
        ("Total greenhouse gas emissions excluding LULUCF (Mt CO2e)", True),
        ("Total greenhouse gas emissions excluding LULUCF per capita (t CO2e/capita)", False),
        ("Renewable energy consumption (% of total final energy consumption)", False),
        ("CO2 emissions (metric tons per capita)", False),
    ],
)
def test_uma_serie_ja_por_habitante_nao_e_um_total(nome: str, total: bool) -> None:
    assert orchestrator._e_um_total({"indicator_name": nome}) is total


# --- "por ___" na quantidade e na unidade pedidas, e o país por extenso (ADR 466) ---


def _estado_por(unidade, quantidade=None, massa=None):
    """A frase não tem "per capita" nem nada que o padrão reconheça."""
    estado = _estado_por_habitante()
    estado["rewritten"] = estado["rewritten"].model_copy(
        update={"standalone_question_en": "For every so many of them, how much was it?"}
    )
    intent = estado["rewritten"].intents[0]
    intent.per_unit, intent.per_quantity, intent.mass_unit = unidade, quantidade, massa
    return estado


@pytest.mark.parametrize(
    ("unidade", "codigo"),
    [
        ("population", "SP.POP.TOTL"),
        ("labour_force", "SL.TLF.TOTL.IN"),
        ("gdp", "NY.GDP.MKTP.CD"),
        ("land_area", "AG.LND.TOTL.K2"),
    ],
)
def test_o_divisor_vem_do_que_o_contextualizador_leu(unidade, codigo):
    forcada = orchestrator._normalizacao_do_servidor(_estado_por(unidade, 100000))
    assert forcada["name"] == "fetch_denominator"
    assert forcada["arguments"]["indicator_code"] == codigo


def test_sem_divisor_lido_nem_escrito_nao_ha_divisao():
    assert orchestrator._normalizacao_do_servidor(_estado_por(None)) is None


def test_a_escala_pedida_vai_na_conta_do_servidor():
    estado = _estado_por("population", 1000000, "kg")
    estado["messages"] = [
        *estado["messages"],
        _chamada("call_den", "fetch_denominator", {"indicator_code": "SP.POP.TOTL"}),
    ]
    estado["tool_call_results"] = {**estado["tool_call_results"], "call_den": _POPULACAO}
    argumentos = orchestrator._normalizacao_do_servidor(estado)["arguments"]
    assert argumentos["per_quantity"] == 1000000
    assert argumentos["mass_unit"] == "kg"


def _par(nome, codigo_divisor, valor, divisor):
    from src.agents import tools_registry

    def serie(codigo, nome_serie, v):
        pacote = {"indicator_code": codigo, "country_code": "AAA", "values": {"2021": v}}
        return {"indicator_code": codigo, "indicator_name": nome_serie, "bundles": [pacote]}

    return tools_registry._alinhar_para_normalizacao(
        serie("X", nome, valor), serie(codigo_divisor, "Divisor", divisor)
    )


@pytest.mark.parametrize(
    ("nome", "divisor", "valores", "pedido", "saida", "unidade", "escrito"),
    [
        # Uma série sem unidade no nome conta-se a si própria.
        (
            "Patent applications, residents",
            "SL.TLF.TOTL.IN",
            (1557, 2799945),
            {"por_quantos": 100000},
            55.608235,
            "Patent applications, residents per 100,000 members of the labour force",
            "55.61",
        ),
        # Quilogramas por dólar, e não toneladas por milhão de dólares.
        (
            "CO2 emissions (Mt CO2e)",
            "NY.GDP.MKTP.CD",
            (241.9078, 197112255360.612),
            {"por_quantos": 1, "massa": "kg"},
            1.227259,
            "kg CO2e per US$ of GDP",
            "1.23",
        ),
        # Sem escala pedida fica a de sempre.
        (
            "CO2 emissions (Mt CO2e)",
            "NY.GDP.MKTP.CD",
            (241.9078, 197112255360.612),
            {},
            1227.259054,
            "tonnes CO2e per million US$ of GDP",
            "1227.26",
        ),
        # O número já arredondado: em prosa o modelo cortava 5544.9955 para 5544.99.
        (
            "GHG emissions (Mt CO2e)",
            "AG.LND.TOTL.K2",
            (186.7, 33670),
            {"por_quantos": 1},
            5544.995545,
            "tonnes CO2e per sq. km",
            "5545.00",
        ),
    ],
)
def test_a_divisao_sai_na_escala_pedida(nome, divisor, valores, pedido, saida, unidade, escrito):
    from src.agents import tools_registry

    feita = tools_registry._razao_do_servidor(_par(nome, divisor, *valores), "2021", **pedido)
    assert feita["output"] == pytest.approx(saida, rel=1e-6)
    assert feita["unit"] == unidade
    assert feita["write_as"] == escrito


def test_um_pais_escrito_por_extenso_conta_mesmo_com_um_nome_parecido():
    """ "Russia" acerta em cheio e "Belarus" fica a 0.91: o veredicto do ano perdia-se."""
    for nome, codigo in (("Russia", "RUS"), ("Gambia", "GMB")):
        estado = _estado_por_habitante(paises=(nome,))
        assert orchestrator._paises_da_pergunta(estado) == [codigo]
    # Uma ambiguidade verdadeira continua por decidir.
    assert orchestrator._paises_da_pergunta(_estado_por_habitante(paises=("Congo",))) == []


# --- the years of a calculation, in the two tools (ADR 469) --------------------

_DE_2005_A_2023 = {
    "tool_call_id": "call_fetch",
    "bundles": [
        {
            "country_code": "BRA",
            "indicator_code": "EN.GHG.ALL.MT.CE.AR5",
            "values": {str(a): float(a) for a in range(2005, 2024)},
        }
    ],
}


def _entrada(ano: str) -> dict:
    return {
        "source_tool_call_id": "call_fetch",
        "country_code": "BRA",
        "indicator_code": "EN.GHG.ALL.MT.CE.AR5",
        "year": ano,
    }


async def test_o_compute_recusa_anos_que_a_pergunta_nao_pede():
    estado = _estado(fetch=_DE_2005_A_2023)
    certo = await tools_registry.compute(
        {"operation": "difference", "inputs": [_entrada("2010"), _entrada("2022")]}, estado
    )
    assert "error" not in certo.content
    errado = await tools_registry.compute(
        {"operation": "difference", "inputs": [_entrada("2011"), _entrada("2022")]}, estado
    )
    assert errado.content["error"] == "years_not_asked"
    assert "2011" in errado.content["message"]


async def test_a_sandbox_recusa_um_pedido_com_outros_anos_sem_gastar_o_modelo():
    completar = AsyncMock()
    with patch("src.agents.tools_registry.llm.complete", completar):
        resultado = await tools_registry.run_analysis(
            {"question": "Change from 2011 to 2022", "source_tool_call_id": "call_fetch"},
            _estado(fetch=_DE_2005_A_2023),
        )
    assert resultado.content["error"] == "years_not_asked"
    completar.assert_not_awaited()


async def test_a_sandbox_so_recebe_os_anos_da_pergunta():
    completar = AsyncMock(side_effect=TimeoutError("stop here"))
    prompt = LoadedPrompt(
        name="analysis_generate_code", version="1.4.0", template="{question}|{data_json}"
    )
    with (
        patch("src.agents.tools_registry.llm.complete", completar),
        patch(
            "src.agents.tools_registry.prompts.get_active_prompt", AsyncMock(return_value=prompt)
        ),
        patch("src.agents.tools_registry._record_audit_event", AsyncMock()),
    ):
        await tools_registry.run_analysis(
            {"question": "How volatile was it?", "source_tool_call_id": "call_fetch"},
            _estado(fetch=_DE_2005_A_2023),
        )
    enviado = completar.await_args.args[0]
    assert "'2010'" in enviado and "'2022'" in enviado
    assert "'2009'" not in enviado and "'2023'" not in enviado

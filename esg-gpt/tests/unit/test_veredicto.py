"""A resposta de uma pergunta "qual deles" passa a AFIRMAR o vencedor.

O defeito, medido ao vivo no D-08: a pergunta diz "say which improved more" e a
resposta entregue foi "Normalized to 2000 = 100, Ethiopia's under-5 mortality
in 2022 is 48.608 ... and Viet Nam's is 60.726." Os dois números certos, a
conclusão em lado nenhum — e o avaliador deu-a por boa, porque o
`answer_selects` elege a Etiópia na estrutura e a palavra "Ethiopia" aparece no
texto. Ele só vê que o nome APARECE, não que algo foi afirmado sobre ele.

Por que o servidor escreve a linha em vez de recusar a resposta: nenhuma regra
sobre o texto distingue um veredicto de uma enumeração. "Ethiopia improved
more." nomeia só o vencedor; "Ethiopia improved more than Viet Nam." é
igualmente correcta e nomeia os dois. O custo de errar escrevendo é uma
redundância; o de errar recusando seria rejeitar uma resposta certa.
"""

import pytest

from src.agents import report
from src.i18n import catalog
from src.tools import operations


def _estado(**overrides) -> dict:
    estado = {"locale": "en", "selection_verdict": None}
    estado.update(overrides)
    return estado


# --- a linha ---------------------------------------------------------------


def test_sem_veredicto_nao_ha_linha():
    """A metade mais importante: uma pergunta que não pede uma escolha não
    ganha linha nenhuma. O D-11 quer os dois números e elege ninguém."""
    assert report._verdict_note(_estado()) is None


def test_o_vencedor_e_afirmado_pelo_nome_na_lingua_da_resposta():
    """O rótulo é um código ISO3; a resposta tem de dizer o NOME, e na língua
    em que é escrita — a mesma regra dos menus de clarificação."""
    estado = _estado(locale="pt", selection_verdict={"vencedor": "ETH"})
    linha = report._verdict_note(estado)
    assert "Etiópia" in linha
    assert "ETH" not in linha


def test_em_ingles_diz_ethiopia():
    estado = _estado(selection_verdict={"vencedor": "ETH"})
    assert report._verdict_note(estado).strip() == "Answer: Ethiopia."


def test_um_rotulo_que_nao_e_pais_sai_como_esta():
    """Uma pergunta "em que ano" elege um ANO, não um país, e o resolvedor de
    nomes não tem o que lhe fazer."""
    estado = _estado(selection_verdict={"vencedor": "2016"})
    assert "2016" in report._verdict_note(estado)


def test_a_linha_entra_na_resposta_entregue():
    """Sem isto o veredicto existia no estado e não chegava a ninguém."""
    assert report._verdict_note(_estado(selection_verdict={"vencedor": "ZAF"}))


# --- o catálogo ------------------------------------------------------------


def test_a_chave_existe_em_todas_as_linguas_suportadas():
    """O `test_report` já exige isto de todas as chaves; aqui fica dito porquê
    esta é uma PALAVRA e não uma frase — 47 traduções de "Resposta" são
    defensáveis, de uma frase comparativa não seriam."""
    faltam = catalog.SUPPORTED_LOCALES - set(catalog._REPORT_MESSAGES["note_verdict"])
    assert not faltam, sorted(faltam)


def test_uma_lingua_nao_suportada_cai_no_ingles():
    assert catalog.get("note_verdict", "xx", winner="Ethiopia") == catalog.get(
        "note_verdict", "en", winner="Ethiopia"
    )


# --- e o sinal, que NÃO é do modelo ----------------------------------------


def test_o_sinal_vem_da_operacao_e_nao_da_pergunta():
    """A razão por que o veredicto pode ser afirmado pelo servidor: "qual teve
    a maior queda" é o MÁXIMO com `difference` e o MÍNIMO com
    `percent_change`. Medido no D-02, e é por isso que nenhuma constante serve
    e o modelo não pode decidir o sinal (ADR 267)."""
    assert operations.OPERACOES["difference"].maior_significa == "diminuicao"
    assert operations.OPERACOES["percent_change"].maior_significa == "aumento"
    assert operations._EXTREMO[("largest_decrease", "diminuicao")] == "max"
    assert operations._EXTREMO[("largest_decrease", "aumento")] == "min"


def test_o_caso_do_d08_resolve_para_o_minimo():
    """`index_to_base`: um índice MAIOR significa que a mortalidade subiu, logo
    "melhorou mais" é o mínimo. Etiópia 48.608 contra Viet Nam 60.726."""
    assert operations.OPERACOES["index_to_base"].maior_significa == "aumento"
    assert operations._EXTREMO[("largest_decrease", "aumento")] == "min"


@pytest.mark.parametrize("criterio", sorted(operations.CRITERIOS))
def test_todo_o_criterio_resolve_para_um_extremo(criterio):
    """Um critério sem extremo definido devolveria um KeyError no meio do
    turno. `highest`/`lowest` não dependem do sinal da operação; os outros
    dois dependem, e têm de ter entrada para os dois sentidos."""
    if criterio in ("highest", "lowest"):
        return
    for sentido in ("aumento", "diminuicao"):
        assert operations._EXTREMO[(criterio, sentido)] in ("max", "min")


# --- o lado do servidor: só se os dois concordarem -------------------------


from src.agents import orchestrator  # noqa: E402
from tests.unit.test_selection_retry import _state  # noqa: E402


def test_a_escolha_certa_produz_veredicto():
    """`difference` sobre o caso do D-02: o vencedor de "maior queda" é o
    MÁXIMO (+7910 da África do Sul contra −86268 e −7705)."""
    veredicto = orchestrator._veredicto_do_servidor(_state("v3"))
    assert veredicto is not None
    assert veredicto["vencedor"] == "ZAF"
    assert veredicto["criterio"] == "largest_decrease"
    assert veredicto["operacao"] == "difference"


def test_a_escolha_errada_nao_produz_veredicto_nenhum():
    """A condição que torna isto mais seguro do que hoje. Se o modelo elegeu
    outro, o servidor NÃO afirma o seu — recusa a resposta (`_selecao_errada`).
    Sem isto, um critério mal declarado tornava uma resposta errada mais
    confiante: era o único sítio onde escrever o veredicto piorava as coisas."""
    assert orchestrator._veredicto_do_servidor(_state("v1")) is None
    # E a recusa que trata esse caso continua a disparar.
    assert orchestrator._selecao_errada(_state("v1")) is not None


def test_sem_criterio_nao_ha_veredicto():
    """O servidor não inventa a intenção: sem o critério não sabe o que conta
    como ganhar, e a resposta nem é entregue (`_criterio_em_falta`)."""
    assert orchestrator._veredicto_do_servidor(_state("v3", selection_criterion=None)) is None


def test_sem_eleicao_o_servidor_escreve_o_vencedor_de_qualquer_modo():
    """A mudança do ADR 274. Antes, sem `answer_selects` o servidor calava-se —
    e era essa dependência que fazia o D-02 falhar: o campo que identifica o
    vencedor vem numa corrida e não vem na seguinte. O critério, que vem da
    PERGUNTA, basta."""
    veredicto = orchestrator._veredicto_do_servidor(_state(None))
    assert veredicto is not None
    assert veredicto["vencedor"] == "ZAF"
    # E sem eleição não há nada a refutar: nenhuma recusa.
    assert orchestrator._selecao_errada(_state(None)) is None


def test_o_que_separa_o_D11_e_o_CRITERIO_e_nao_a_eleicao():
    """O D-11 ("Brasil e Polónia") quer os dois números e nenhum vencedor. As
    suas chamadas são indistinguíveis das de um superlativo, e desde o ADR 274 a
    eleição do modelo já não é o que os separa — é o critério, que o
    Contextualizador só escreve quando a pergunta pede UM vencedor.

    Esta é a propriedade de segurança que substitui a antiga: sem critério, o
    servidor não afirma vencedor nenhum, mesmo tendo os dados todos para o
    calcular."""
    sem_criterio = _state(None, criterio=None)
    sem_criterio["rewritten"] = None
    assert orchestrator._veredicto_do_servidor(sem_criterio) is None
    assert orchestrator._comparacao_a_refazer(sem_criterio) is None


def test_um_empate_nao_e_afirmado():
    """Afirmar um vencedor onde há dois era pior do que não afirmar nenhum.

    O empate constrói-se no FETCH e não nos valores declarados: o servidor
    recalcula a partir dos `inputs` da citação (ADR 259), pelo que mexer no
    `value` que o modelo escreveu não muda a comparação — e um teste que o
    fizesse passava pelo caminho da discordância, não pelo do empate."""
    empatados = _state("v2")
    fetch = empatados["tool_call_results"]["c1"]
    # ETH e ZAF com a MESMA queda, e a MAIOR: são os dois vencedores. O AGO
    # cai menos. (`difference` lê 2015 menos 2020, logo queda maior = número
    # maior, e `maior_significa="diminuicao"` resolve "largest_decrease" para
    # o máximo.)
    empatados["tool_call_results"] = {
        "c1": {
            **fetch,
            "bundles": [
                {**b, "values": {"2015": 1000.0, "2020": 400.0}}
                if b["country_code"] in ("ETH", "ZAF")
                else {**b, "values": {"2015": 1000.0, "2020": 900.0}}
                for b in fetch["bundles"]
            ],
        }
    }
    assert orchestrator._veredicto_do_servidor(empatados) is None


# --- a forma do run_analysis: UMA citação para todos os candidatos ---------

_FETCH_D02 = {
    "tool_call_id": "c1",
    "bundles": [
        {"country_code": p, "indicator_code": "AG.LND.FRLS.HA", "values": {"2015": a, "2020": b}}
        for p, a, b in (
            ("AGO", 161711.0, 247979.0),
            ("ETH", 10276.0, 17981.0),
            ("ZAF", 70157.0, 62247.0),
        )
    ],
}
_INPUTS_D02 = [
    {
        "source_tool_call_id": "c1",
        "country_code": p,
        "indicator_code": "AG.LND.FRLS.HA",
        "year": y,
    }
    for p in ("AGO", "ETH", "ZAF")
    for y in ("2015", "2020")
]


def _state_run_analysis(pais_citado: str, **extra) -> dict:
    """O estado EXACTO que o D-02 produziu depois do ADR 268: uma citação, com
    os seis pontos dos três países nos seus `inputs`."""
    return {
        "trace_id": "t-1",
        "tool_call_results": {"c1": _FETCH_D02},
        "cited_values": [
            {
                "placeholder": "v1",
                "value": 7910.0,
                "country_code": pais_citado,
                "kind": "computed",
                "inputs": _INPUTS_D02,
            }
        ],
        "answer_selects": "v1",
        "selection_criterion": "largest_decrease",
        "final_answer": "...",
        "iteration_count": 3,
        "messages": [
            {
                "role": "assistant",
                "tool_calls": [{"id": "call_submit", "function": {"name": "submit_final_answer"}}],
            }
        ],
        "terminal_reason": None,
        "refusals": [],
        **extra,
    }


def test_os_candidatos_sao_reconstruidos_dos_inputs_de_uma_citacao():
    """A forma que o `_candidatos_citados` não via, e que desde o ADR 268 é a
    única que existe: o `run_analysis` compara os três países no código e
    devolve o valor do vencedor, pelo que a resposta cita UM valor. Era por
    isto que a recusa do ADR 267 tinha deixado de disparar."""
    candidatos, eleito = orchestrator._candidatos_de_uma_citacao(_state_run_analysis("ZAF"))
    assert sorted(candidatos) == ["AGO", "ETH", "ZAF"]
    assert eleito == "ZAF"


def test_nesta_forma_o_veredicto_dispara():
    veredicto = orchestrator._veredicto_do_servidor(_state_run_analysis("ZAF"))
    assert veredicto == {
        "vencedor": "ZAF",
        "criterio": "largest_decrease",
        "operacao": "difference",
        "valor": 7910.0,
    }


def test_nesta_forma_a_escolha_errada_tambem_e_recusada():
    diagnostico = orchestrator._selecao_errada(_state_run_analysis("AGO"))
    assert diagnostico is not None
    assert diagnostico["elegeu"] == "AGO"
    assert diagnostico["vencedor"] == "ZAF"
    # Não se pede um `answer_selects` novo: há uma citação só, e o marcador já
    # está certo. O que está errado é a FRASE.
    assert diagnostico["marcador_certo"] is None


def test_a_escolha_certa_nesta_forma_nao_e_recusada():
    assert orchestrator._selecao_errada(_state_run_analysis("ZAF")) is None


def test_um_input_sem_pais_nao_deixa_reconstruir():
    """Agrupar por país exige que todos tenham país: um input sem ele faria um
    candidato fantasma, ou atribuiria pontos ao candidato errado."""
    estado = _state_run_analysis("ZAF")
    estado["cited_values"][0]["inputs"] = [
        {k: v for k, v in e.items() if k != "country_code"} if i == 0 else e
        for i, e in enumerate(_INPUTS_D02)
    ]
    assert orchestrator._candidatos_de_uma_citacao(estado) is None


def test_numeros_de_pontos_diferentes_nao_sao_comparaveis():
    """Dois anos para um país e três para outro não são a mesma quantidade, e
    eleger entre elas não significa nada."""
    estado = _state_run_analysis("ZAF")
    estado["cited_values"][0]["inputs"] = [*_INPUTS_D02, _INPUTS_D02[0]]
    assert orchestrator._candidatos_de_uma_citacao(estado) is None


def test_um_pais_com_dois_anos_so_e_comparacao_se_a_pergunta_pedir():
    """O caso delicado, e vale a pena escrevê-lo por extenso.

    O D-01 ("quanto variaram as emissões entre 2010 e 2022") tem UM país e DOIS
    anos: os dois anos são os INPUTS de um `percent_change`, não dois
    candidatos. O D-07 ("em que ANO foi maior") tem a mesma forma — um ponto por
    ano — e ali os anos SÃO os candidatos. Estruturalmente são indistinguíveis.

    O que os separa é o CRITÉRIO, que vem da pergunta: o D-07 recebe `highest`,
    o D-01 não recebe nenhum. Por isso a reconstrução devolve candidatos por ano
    nos dois (é o que ela faz: agrupar), e é o portão do `_comparacao_a_refazer`
    que trava o D-01 — sem critério, nenhum veredicto, embora os dados dessem
    para calcular um.

    A consequência, e fica declarada: um critério inventado numa pergunta que
    não pede vencedor produziria "Answer: 2022." Esse é o ponto de confiança que
    o ADR 274 desloca para o Contextualizador."""
    estado = _state_run_analysis("BRA")
    estado["cited_values"][0]["inputs"] = [e for e in _INPUTS_D02 if e["country_code"] == "AGO"]
    # A reconstrução agrupa por ano, porque só há um país.
    candidatos, eleito = orchestrator._candidatos_de_uma_citacao(estado)
    assert sorted(candidatos) == ["2015", "2020"]
    assert eleito is None  # a citação diz "BRA", que não é nenhum dos grupos
    # E sem critério o portão fecha: é aqui que o D-01 para.
    estado["selection_criterion"] = None
    estado["rewritten"] = None
    assert orchestrator._comparacao_a_refazer(estado) is None
    assert orchestrator._veredicto_do_servidor(estado) is None


# --- a comparação entre ANOS, não só entre países --------------------------

_FETCH_SERIE = {
    "tool_call_id": "c1",
    "bundles": [
        {
            "country_code": "BRA",
            "indicator_code": "AG.LND.FRLS.HA",
            "values": {"2018": 100.0, "2019": 80.0, "2020": 140.0},
        }
    ],
}
_INPUTS_SERIE = [
    {
        "source_tool_call_id": "c1",
        "country_code": "BRA",
        "indicator_code": "AG.LND.FRLS.HA",
        "year": y,
    }
    for y in ("2018", "2019", "2020")
]


def _state_serie(ano_citado: str, criterio: str = "lowest") -> dict:
    """ "Em que ANO foi menor" — um país, vários anos. Agrupar só por país dava
    um candidato e nenhuma comparação (D-07)."""
    return {
        "trace_id": "t-1",
        "tool_call_results": {"c1": _FETCH_SERIE},
        "cited_values": [
            {
                "placeholder": "v1",
                "value": 80.0,
                "country_code": "BRA",
                "year": ano_citado,
                "kind": "computed",
                "inputs": _INPUTS_SERIE,
            }
        ],
        "answer_selects": "v1",
        "selection_criterion": criterio,
        "final_answer": "...",
        "iteration_count": 3,
        "messages": [
            {
                "role": "assistant",
                "tool_calls": [{"id": "call_submit", "function": {"name": "submit_final_answer"}}],
            }
        ],
        "terminal_reason": None,
        "refusals": [],
    }


def test_os_candidatos_podem_ser_ANOS():
    candidatos, eleito = orchestrator._candidatos_de_uma_citacao(_state_serie("2019"))
    assert sorted(candidatos) == ["2018", "2019", "2020"]
    assert eleito == "2019"


def test_o_veredicto_sobre_anos_elege_o_ano():
    assert orchestrator._veredicto_do_servidor(_state_serie("2019")) == {
        "vencedor": "2019",
        "criterio": "lowest",
        "operacao": "identity",
        "valor": 80.0,
    }
    assert (
        orchestrator._veredicto_do_servidor(_state_serie("2020", "highest"))["vencedor"] == "2020"
    )


def test_o_ano_errado_tambem_e_recusado():
    diagnostico = orchestrator._selecao_errada(_state_serie("2018"))
    assert diagnostico["elegeu"] == "2018"
    assert diagnostico["vencedor"] == "2019"


def test_um_valor_unico_nao_tem_direcao_de_mudanca():
    """`identity` tem `maior_significa=None` de propósito: "qual caiu mais"
    sobre um ponto só não significa nada, e os critérios de mudança ficam
    estruturalmente de fora em vez de darem um vencedor inventado."""
    assert operations.OPERACOES["identity"].maior_significa is None
    assert orchestrator._veredicto_do_servidor(_state_serie("2019", "largest_decrease")) is None


def test_a_formula_do_identity_nao_desempacota_dois_valores():
    """Com um input só, o `valores[1]` levanta IndexError — que não é
    `OperacaoInvalida` e por isso atravessava o try/except do
    `_operacao_comum`, rebentando o turno em vez de descartar a operação."""
    resultado, formula = operations.calcular("identity", [80.0], [2019])
    assert resultado == 80.0
    assert formula == "80.0"


# --- o critério vem de quem LÊ a pergunta (ADR 273) ------------------------

from src.models.contracts import QuestionIntent, RewrittenQuestion  # noqa: E402


def _com_intencao(criterio_da_intencao, criterio_do_orquestrador=None) -> dict:
    estado = _state_run_analysis("ZAF")
    estado["selection_criterion"] = criterio_do_orquestrador
    estado["rewritten"] = RewrittenQuestion(
        standalone_question="Which of Angola, Ethiopia and South Africa had the largest drop?",
        used_history=False,
        confidence=1.0,
        intents=[
            QuestionIntent(
                text="q",
                in_scope=True,
                indicator="tree cover loss",
                selection_criterion=criterio_da_intencao,
            )
        ],
    )
    return estado


def test_o_criterio_do_contextualizador_basta():
    """A peça que tirava o veredicto de dormente. O orquestrador declarou o
    critério ZERO vezes em quatro corridas — lá é uma instrução num prompt de
    5400 tokens, no meio da tarefa. Aqui é uma pergunta pequena sobre o texto
    que o Contextualizador já decompõe, na chamada que já se paga."""
    estado = _com_intencao("largest_decrease", None)
    assert orchestrator._criterio_declarado(estado) == "largest_decrease"
    assert orchestrator._veredicto_do_servidor(estado)["vencedor"] == "ZAF"


def test_sem_nenhum_dos_dois_nao_ha_veredicto():
    assert orchestrator._criterio_declarado(_com_intencao(None, None)) is None
    assert orchestrator._veredicto_do_servidor(_com_intencao(None, None)) is None


def test_o_do_orquestrador_continua_a_valer():
    """Sem a versão do prompt que preenche o campo, o comportamento é o de
    antes — um campo novo num contrato não pode exigir o prompt novo."""
    estado = _com_intencao(None, "largest_decrease")
    assert orchestrator._criterio_declarado(estado) == "largest_decrease"


def test_criterios_diferentes_em_pedidos_diferentes_nao_decidem():
    """Duas intenções com critérios opostos na mesma mensagem não dizem qual
    governa esta resposta, e escolher um era o servidor a adivinhar."""
    estado = _com_intencao("largest_decrease", None)
    estado["rewritten"] = RewrittenQuestion(
        standalone_question="q",
        used_history=False,
        confidence=1.0,
        intents=[
            QuestionIntent(text="a", in_scope=True, selection_criterion="largest_decrease"),
            QuestionIntent(text="b", in_scope=True, selection_criterion="highest"),
        ],
    )
    assert orchestrator._criterio_declarado(estado) is None


def test_com_o_criterio_lido_nao_se_exige_nada_ao_modelo():
    """E por isso isto não custa uma recusa nem uma ida: a cadeia fecha sem
    pedir nada de novo ao orquestrador."""
    estado = _com_intencao("largest_decrease", None)
    assert orchestrator._criterio_em_falta(estado) is None


def test_uma_etiqueta_fora_das_quatro_e_ignorada_e_nao_rebenta():
    """A propriedade de segurança do conjunto FECHADO de critérios.

    "Cresceu menos" é uma pergunta legítima que as quatro etiquetas não
    expressam: com `percent_change` a dar +5%, +40% e -12%, o `lowest` devolve
    -12% — que não cresceu, caiu. Seria um extremo CONDICIONADO (filtrar quem
    subiu, depois o mínimo), não um extremo, e a tabela `_EXTREMO` não o sabe
    dizer. Nenhuma das 165 perguntas do conjunto o pede, e o `run_analysis`
    serve-o escrevendo a comparação em código.

    O que este teste fixa é o comportamento quando aparecer: o servidor não
    afirma veredicto nenhum e não recusa nada — a resposta sai pelo caminho
    normal. Degrada em silêncio, não em erro nem em afirmação errada."""
    estado = _com_intencao("smallest_increase", None)
    assert orchestrator._criterio_declarado(estado) is None
    assert orchestrator._veredicto_do_servidor(estado) is None
    assert orchestrator._selecao_errada(estado) is None
    assert report._verdict_note({"locale": "en", "selection_verdict": None}) is None


def test_o_eixo_da_comparacao_vem_da_PERGUNTA_e_nao_da_citacao():
    """O buraco que o recurso ao ANO abria, apanhado ao vivo no D-02.

    A pergunta nomeia TRÊS países, mas a citação declarou só os dois pontos do
    vencedor. Agrupar por ano fazia de 2015 e 2020 dois candidatos — quando são
    os dois INPUTS de uma subtracção — e com um critério de NÍVEL teria escrito
    "Answer: 2015." para uma pergunta que pede um país. Na corrida real salvou o
    acaso: `largest_decrease` é incompatível com o `identity`. Este teste usa
    `highest`, que é o caso em que o acaso não salvava."""
    estado = _state_run_analysis("ZAF")
    estado["selection_criterion"] = "highest"
    estado["cited_values"][0]["inputs"] = [e for e in _INPUTS_D02 if e["country_code"] == "ZAF"]
    estado["rewritten"] = RewrittenQuestion(
        standalone_question="Which of Angola, Ethiopia and South Africa had the largest drop?",
        used_history=False,
        confidence=1.0,
        intents=[
            QuestionIntent(
                text="q",
                in_scope=True,
                indicator="tree cover loss",
                countries=["Angola", "Ethiopia", "South Africa"],
                selection_criterion="highest",
            )
        ],
    )
    # A reconstrução a partir da citação não serve: o eixo dos ANOS está fechado.
    assert orchestrator._candidatos_de_uma_citacao(estado) is None
    # E o veredicto sai pelo eixo certo — os PAÍSES que a pergunta nomeou,
    # completados do fetch (ADR 275). Nunca um ano.
    veredicto = orchestrator._veredicto_do_servidor(estado)
    assert veredicto["vencedor"] == "ZAF"
    assert veredicto["vencedor"] not in ("2015", "2020")


def test_os_candidatos_vem_da_pergunta_quando_a_citacao_so_traz_o_vencedor():
    """A última dependência a cair, medida ao vivo no D-02: a resposta declara
    só os dois pontos do vencedor — "South Africa ... from 70157 in 2015 to
    62247 in 2020" — e sem os outros dois candidatos o servidor calava-se numa
    pergunta que pedia exactamente uma comparação.

    Os candidatos passam a vir dos países que o Contextualizador leu da
    pergunta, e os valores das MESMAS moradas que a resposta usou, com o país
    trocado. O indicador e os anos continuam a ser os que a citação declara: não
    se escolhe a janela nem a série, só se completa o conjunto."""
    estado = _state_run_analysis("ZAF")
    estado["cited_values"][0]["inputs"] = [e for e in _INPUTS_D02 if e["country_code"] == "ZAF"]
    estado["rewritten"] = RewrittenQuestion(
        standalone_question="Which of Angola, Ethiopia and South Africa had the largest drop?",
        used_history=False,
        confidence=1.0,
        intents=[
            QuestionIntent(
                text="q",
                in_scope=True,
                indicator="tree cover loss",
                countries=["Angola", "Ethiopia", "South Africa"],
                selection_criterion="largest_decrease",
            )
        ],
    )
    candidatos, eleito = orchestrator._candidatos_da_pergunta(estado)
    assert sorted(candidatos) == ["AGO", "ETH", "ZAF"]
    assert eleito == "ZAF"
    assert orchestrator._veredicto_do_servidor(estado)["vencedor"] == "ZAF"


def test_um_pais_da_pergunta_sem_dados_nao_da_veredicto():
    """Eleger entre os candidatos que sobraram respondia a uma pergunta
    diferente daquela que foi feita."""
    estado = _state_run_analysis("ZAF")
    estado["cited_values"][0]["inputs"] = [e for e in _INPUTS_D02 if e["country_code"] == "ZAF"]
    estado["tool_call_results"] = {
        "c1": {
            **_FETCH_D02,
            "bundles": [b for b in _FETCH_D02["bundles"] if b["country_code"] != "ETH"],
        }
    }
    estado["rewritten"] = RewrittenQuestion(
        standalone_question="q",
        used_history=False,
        confidence=1.0,
        intents=[
            QuestionIntent(
                text="q",
                in_scope=True,
                countries=["Angola", "Ethiopia", "South Africa"],
                selection_criterion="largest_decrease",
            )
        ],
    )
    assert orchestrator._candidatos_da_pergunta(estado) is None
    assert orchestrator._veredicto_do_servidor(estado) is None


def test_com_UM_pais_na_pergunta_o_eixo_dos_anos_continua_a_valer():
    """A outra metade: o D-07 pergunta em que ANO, nomeia um país, e os anos
    SÃO os candidatos. A guarda não pode fechar esse caminho."""
    estado = _state_serie("2019")
    estado["rewritten"] = RewrittenQuestion(
        standalone_question="In which year was Brazil's loss lowest?",
        used_history=False,
        confidence=1.0,
        intents=[
            QuestionIntent(
                text="q",
                in_scope=True,
                indicator="tree cover loss",
                countries=["Brazil"],
                selection_criterion="lowest",
            )
        ],
    )
    assert orchestrator._veredicto_do_servidor(estado)["vencedor"] == "2019"


def test_a_ordem_dos_anos_e_do_servidor_e_nao_do_modelo():
    """A ordem decide o SINAL, e o sinal decide o vencedor: `difference` é
    `a - b` e `percent_change` é `(b - a) / a`. Com 2020 declarado antes de
    2015, herdar a ordem do modelo invertia o resultado de cada candidato.

    A biblioteca espera o mais antigo primeiro — o `cagr` chega a validá-lo — e
    essa é uma convenção do servidor, não uma informação a pedir."""
    normal = _state_run_analysis("ZAF")
    normal["cited_values"][0]["inputs"] = [e for e in _INPUTS_D02 if e["country_code"] == "ZAF"]
    invertido = _state_run_analysis("ZAF")
    invertido["cited_values"][0]["inputs"] = list(
        reversed([e for e in _INPUTS_D02 if e["country_code"] == "ZAF"])
    )
    pergunta = RewrittenQuestion(
        standalone_question="q",
        used_history=False,
        confidence=1.0,
        intents=[
            QuestionIntent(
                text="q",
                in_scope=True,
                countries=["Angola", "Ethiopia", "South Africa"],
                selection_criterion="largest_decrease",
            )
        ],
    )
    normal["rewritten"] = invertido["rewritten"] = pergunta
    assert orchestrator._candidatos_da_pergunta(normal) == orchestrator._candidatos_da_pergunta(
        invertido
    )
    assert orchestrator._veredicto_do_servidor(invertido)["vencedor"] == "ZAF"


def test_a_ordem_tambem_e_do_servidor_na_forma_da_citacao():
    """O mesmo na outra forma de reconstrução: os pontos de cada candidato são
    ordenados aqui, não pela ordem em que o modelo escreveu os `inputs`."""
    direto = _state_run_analysis("ZAF")
    ao_contrario = _state_run_analysis("ZAF")
    ao_contrario["cited_values"][0]["inputs"] = list(reversed(_INPUTS_D02))
    assert orchestrator._candidatos_de_uma_citacao(direto) == (
        orchestrator._candidatos_de_uma_citacao(ao_contrario)
    )


# --- a OPERAÇÃO vem da pergunta, com `difference` prioritária (ADR 276) -----


def _com_operacao(operacao, criterio="largest_decrease") -> dict:
    estado = _state_run_analysis("ZAF")
    estado["selection_criterion"] = criterio
    estado["rewritten"] = RewrittenQuestion(
        standalone_question="q",
        used_history=False,
        confidence=1.0,
        intents=[
            QuestionIntent(
                text="q",
                in_scope=True,
                countries=["Angola", "Ethiopia", "South Africa"],
                selection_criterion=criterio,
                operation=operacao,
            )
        ],
    )
    return estado


def test_sem_declaracao_a_difference_e_prioritaria():
    """A unidade em que o indicador é publicado diz MENOS do que uma
    percentagem, e acrescentar uma escala que os dados não trazem é o erro
    maior. Antes isto saía `difference` por ordem de dicionário — determinista,
    mas por acaso e não por razão."""
    estado = _com_operacao(None)
    candidatos, _ = orchestrator._candidatos_de_uma_citacao(estado)
    assert orchestrator._operacao_comum(candidatos, estado) == "difference"


def test_a_operacao_pedida_ganha_a_prioridade():
    """ "Em percentagem" muda o número que a resposta cita: -11.27% em vez de
    -7910 hectares."""
    estado = _com_operacao("percent_change")
    candidatos, _ = orchestrator._candidatos_de_uma_citacao(estado)
    assert orchestrator._operacao_comum(candidatos, estado) == "percent_change"


def test_a_operacao_nao_muda_o_vencedor():
    """A propriedade que torna isto seguro: para o MESMO critério, as operações
    aplicáveis elegem o mesmo candidato, por construção da tabela `_EXTREMO`.
    No D-02 a África do Sul ganha pelo MÁXIMO com `difference` (+7910) e pelo
    MÍNIMO com `percent_change` (-11.27%) — extremos opostos, mesmo vencedor.
    A operação decide a unidade, não a resposta."""
    for operacao in (None, "difference", "percent_change", "index_to_base"):
        veredicto = orchestrator._veredicto_do_servidor(_com_operacao(operacao))
        assert veredicto["vencedor"] == "ZAF", operacao


def test_uma_operacao_que_nao_serve_todos_e_ignorada():
    """Uma operação declarada que não se aplica a um dos candidatos não os torna
    comparáveis — cai-se na escolha do servidor em vez de falhar o turno."""
    estado = _com_operacao("cagr")
    candidatos, _ = orchestrator._candidatos_de_uma_citacao(estado)
    # `cagr` exige valores positivos e anos distintos; aplica-se aqui, pelo que
    # o teste usa uma operação que NÃO se aplica: `identity` precisa de 1 ponto.
    estado2 = _com_operacao("identity")
    assert orchestrator._operacao_comum(candidatos, estado2) == "difference"


def test_operacoes_diferentes_em_pedidos_diferentes_nao_decidem():
    estado = _com_operacao("difference")
    estado["rewritten"] = RewrittenQuestion(
        standalone_question="q",
        used_history=False,
        confidence=1.0,
        intents=[
            QuestionIntent(text="a", in_scope=True, operation="difference"),
            QuestionIntent(text="b", in_scope=True, operation="percent_change"),
        ],
    )
    assert orchestrator._operacao_da_pergunta(estado) is None


def test_uma_operacao_interna_nunca_e_aceite_da_pergunta():
    """O `identity` serve a selecção e não é para pedir: uma pergunta não pede
    "o valor como está" como operação."""
    estado = _com_operacao("identity")
    assert orchestrator._operacao_da_pergunta(estado) is None


# --- a conta que faltava, feita pelo servidor (ADR 284) -------------------


def _estado_d08(valor_v2=21.627):
    """O estado do D-08 como ele saiu ao vivo: UMA conta (a da Etiópia) e DUAS
    citações, a segunda com o Vietname na etiqueta e o mesmo número."""
    fetch = {
        "tool_call_id": "f1",
        "bundles": [
            {"country_code": p, "indicator_code": "SH.DYN.MORT", "values": {"2000": a, "2022": b}}
            for p, a, b in (("ETH", 144.4, 31.2), ("VNM", 29.4, 17.9))
        ],
    }

    def entradas(pais):
        return [
            {
                "source_tool_call_id": "f1",
                "country_code": pais,
                "indicator_code": "SH.DYN.MORT",
                "year": ano,
            }
            for ano in ("2000", "2022")
        ]

    calc_eth = {
        "output": 21.607,
        "code": "# index_to_base",
        "operation": "index_to_base",
        "inputs_used": [{**e, "value": 1.0} for e in entradas("ETH")],
    }
    return {
        "trace_id": "t-1",
        "tool_call_results": {"f1": fetch, "t-1-pre-calc-0": calc_eth},
        "cited_values": [
            {
                "placeholder": "v1",
                "value": 21.607,
                "kind": "computed",
                "country_code": "ETH",
                "inputs": entradas("ETH"),
            },
            {
                "placeholder": "v2",
                "value": valor_v2,
                "kind": "computed",
                "country_code": "VNM",
                "inputs": entradas("VNM"),
            },
        ],
        "rewritten": None,
        "selection_criterion": None,
    }


def test_o_servidor_faz_a_conta_que_o_modelo_nao_fez():
    """O D-08 ao vivo: o modelo fez UMA conta e citou-a duas vezes, com o
    Vietname na segunda etiqueta — nunca calculou o Vietname. A resposta saiu a
    dizer que os dois países tinham o mesmo índice, com `verificados: 2`.

    O servidor tem tudo para a fazer: a citação declara os seus inputs, os
    valores estão no fetch, e a operação é a que o cálculo IRMÃO usou. Fá-la no
    momento do submit, sem ida ao modelo — ele nunca escreve números, por isso
    com a conta no estado o marcador resolve-se e a prosa sai certa."""
    novas = orchestrator._contas_que_faltam(_estado_d08())
    assert len(novas) == 1
    resultado = next(iter(novas.values()))
    assert resultado["operation"] == "index_to_base"
    # 17.9 / 29.4 * 100 = 60.88 — o índice do Vietname, e NÃO o da Etiópia.
    assert round(resultado["output"], 2) == 60.88
    assert {e["country_code"] for e in resultado["inputs_used"]} == {"VNM"}


def test_uma_citacao_que_ja_tem_a_sua_conta_nao_se_recalcula():
    estado = _estado_d08()
    estado["cited_values"] = estado["cited_values"][:1]  # só a da Etiópia
    assert orchestrator._contas_que_faltam(estado) == {}


def test_sem_UMA_operacao_certa_o_servidor_nao_adivinha():
    """Duas operações no turno não dizem qual governa esta citação."""
    estado = _estado_d08()
    estado["tool_call_results"]["t-1-pre-calc-9"] = {
        "output": 1.0,
        "code": "#",
        "operation": "percent_change",
        "inputs_used": [],
    }
    assert orchestrator._contas_que_faltam(estado) == {}


def test_um_input_que_nao_resolve_deixa_a_lacuna_visivel():
    """Uma conta sobre um buraco é pior do que um marcador por preencher."""
    estado = _estado_d08()
    estado["tool_call_results"]["f1"] = {
        "tool_call_id": "f1",
        "bundles": [
            b for b in estado["tool_call_results"]["f1"]["bundles"] if b["country_code"] != "VNM"
        ],
    }
    assert orchestrator._contas_que_faltam(estado) == {}


# --- a recomputação do servidor ganha ao sandbox (ADR 290) ----------------


def _estado_d05(saida_do_sandbox):
    """O D-05 como ele saiu ao vivo: o sandbox calculou a FRACÇÃO e a prosa
    rotulou-a "%"."""
    fetch = {
        "tool_call_id": "f1",
        "bundles": [
            {
                "country_code": "CPV",
                "indicator_code": "EG.FEC.RNEW.ZS",
                "values": {"2010": 20.47, "2022": 21.03},
            }
        ],
    }
    entradas = [
        {
            "source_tool_call_id": "f1",
            "country_code": "CPV",
            "indicator_code": "EG.FEC.RNEW.ZS",
            "year": ano,
        }
        for ano in ("2010", "2022")
    ]
    return {
        "trace_id": "t-1",
        "tool_call_results": {
            "f1": fetch,
            # Um resultado do SANDBOX: tem `output` e `code`, e NÃO declara
            # `inputs_used` — ele recebe o bloco de dados inteiro.
            "call_sandbox": {"output": saida_do_sandbox, "code": "# gerado pelo modelo"},
        },
        "cited_values": [
            {
                "placeholder": "v1",
                "value": saida_do_sandbox,
                "kind": "computed",
                "country_code": "CPV",
                "inputs": entradas,
            }
        ],
        "rewritten": RewrittenQuestion(
            standalone_question="De quanto foi o crescimento anual médio desde 2010?",
            used_history=False,
            confidence=1.0,
            intents=[
                QuestionIntent(
                    text="q",
                    in_scope=True,
                    countries=["Cabo Verde"],
                    operation="cagr",
                    year_from="2010",
                )
            ],
        ),
        "selection_criterion": None,
    }


def test_o_servidor_refaz_a_conta_que_o_sandbox_deu_em_outra_unidade():
    """Medido ao vivo no D-05: a fórmula do `cagr` na biblioteca traz o `×100` e
    dá 0.225 (por cento ao ano); o código gerado calculava a FRACÇÃO, 0.00225, e
    a prosa rotulava-a "0.00233% ao ano". Número certo na aritmética, unidade
    falsa na frase.

    Isto é o invariante #1 aplicado a uma CONTA — "divergência → corrigir a
    partir da fonte, nunca arranjos do LLM" — e a fonte de um valor calculado é
    a recomputação a partir dos inputs declarados."""
    novas = orchestrator._contas_que_faltam(_estado_d05(0.0022517))
    assert len(novas) == 1
    resultado = next(iter(novas.values()))
    assert resultado["operation"] == "cagr"
    assert round(resultado["output"], 5) == 0.22517
    # E declara as moradas, que é o que a faz ganhar o casamento.
    assert {e["country_code"] for e in resultado["inputs_used"]} == {"CPV"}


def test_um_calculo_do_servidor_que_ja_existe_nao_se_repete():
    """Se o cálculo que casou JÁ declara as moradas, é dele — não se refaz."""
    estado = _estado_d05(0.22517)
    estado["tool_call_results"]["t-1-pre-calc-0"] = {
        "output": 0.22517,
        "code": "# cagr",
        "operation": "cagr",
        "inputs_used": [{**e, "value": 1.0} for e in estado["cited_values"][0]["inputs"]],
    }
    del estado["tool_call_results"]["call_sandbox"]
    assert orchestrator._contas_que_faltam(estado) == {}


def test_sem_operacao_declarada_o_sandbox_fica_com_a_palavra():
    """O D-04 e o D-09 pedem quantidades que a biblioteca não tem — per capita,
    por milhão de dólares. Ali o Contextualizador deixa `operation` vazio
    (ADR 281) e o servidor não se mete: refazer com uma operação que não é a
    pedida substituía um valor certo por outro errado."""
    estado = _estado_d05(0.0022517)
    estado["rewritten"].intents[0].operation = None
    assert orchestrator._contas_que_faltam(estado) == {}


# --- os anos da citação são RECONSTRUÍDOS da janela (ADR 296) -------------


def _estado_fim_aberto(anos_citados):
    """O D-08: pergunta sem ano de fim, dados até 2024."""
    serie = {"2000": 140.1, "2010": 95.0, "2022": 68.1, "2024": 44.5}
    entradas = [
        {
            "source_tool_call_id": "f1",
            "country_code": "ETH",
            "indicator_code": "SH.DYN.MORT",
            **({"year": a} if a else {}),
        }
        for a in anos_citados
    ]
    return {
        "trace_id": "t-1",
        "tool_call_results": {
            "f1": {
                "tool_call_id": "f1",
                "bundles": [
                    {"country_code": "ETH", "indicator_code": "SH.DYN.MORT", "values": serie}
                ],
            }
        },
        "cited_values": [
            {
                "placeholder": "v1",
                "value": 48.6,
                "kind": "computed",
                "country_code": "ETH",
                "inputs": entradas,
            }
        ],
        "rewritten": RewrittenQuestion(
            standalone_question="normalise to their 2000 level and say which improved more",
            used_history=False,
            confidence=1.0,
            intents=[
                QuestionIntent(
                    text="q",
                    in_scope=True,
                    countries=["Ethiopia"],
                    operation="index_to_base",
                    year_from="2000",
                )
            ],
        ),
        "selection_criterion": None,
    }


def _anos_depois(anos_citados):
    saida = orchestrator._com_o_fim_aberto_actualizado(_estado_fim_aberto(anos_citados))
    return [e.get("year") for e in saida[0]["inputs"]]


def test_um_ano_velho_e_substituido_pelo_mais_recente():
    """A pergunta não nomeia fim e os dados vão a 2024: a resposta não é de
    2022."""
    assert _anos_depois(["2000", "2022"]) == ["2000", "2024"]


def test_um_input_SEM_ANO_nao_trava_a_reconstrucao():
    """O defeito que a medição de cinco corridas destapou (1/5). A versão
    anterior REMENDAVA o ano de fim e exigia que TODOS os inputs trouxessem ano;
    o modelo emite inputs sem ano com frequência — uma corrida citou
    `2000, 2024, None` — e com um input assim a citação era saltada inteira,
    deixando o 2022 ficar.

    Esta versão RECONSTRÓI: os anos são os que a janela dá, e o que o modelo
    declarou deixa de ser o ponto de partida."""
    assert _anos_depois(["2000", None]) == ["2000", "2024"]
    assert _anos_depois([None, None]) == ["2000", "2024"]


def test_os_anos_ja_certos_ficam_como_estao():
    assert _anos_depois(["2000", "2024"]) == ["2000", "2024"]


def test_a_aridade_decide_quantos_anos_a_janela_da():
    """`index_to_base` lê dois: os EXTREMOS da janela, não os quatro anos da
    série (ADR 280/286)."""
    assert _anos_depois(["2000", "2010", "2022"]) == ["2000", "2024"]


def test_um_fim_DECLARADO_nao_se_toca():
    """ "Entre 2010 e 2022" nomeia o fim: é da pergunta."""
    estado = _estado_fim_aberto(["2000", "2022"])
    estado["rewritten"].intents[0].year_to = "2022"
    saida = orchestrator._com_o_fim_aberto_actualizado(estado)
    assert [e.get("year") for e in saida[0]["inputs"]] == ["2000", "2022"]


def test_sem_operacao_nao_se_reconstroi_as_cegas():
    """Sem operação não se sabe quantos pontos a janela deve dar, e reconstruir
    trocava uma conta por outra — o caso do D-04 e do D-09 (ADR 281)."""
    estado = _estado_fim_aberto(["2000", "2022"])
    estado["rewritten"].intents[0].operation = None
    saida = orchestrator._com_o_fim_aberto_actualizado(estado)
    assert [e.get("year") for e in saida[0]["inputs"]] == ["2000", "2022"]


def test_uma_citacao_entre_PAISES_nao_se_reconstroi():
    """Uma citação que cruza países não tem um "fim da série" só dela."""
    estado = _estado_fim_aberto(["2000", "2022"])
    estado["cited_values"][0]["inputs"][1]["country_code"] = "VNM"
    saida = orchestrator._com_o_fim_aberto_actualizado(estado)
    assert [e.get("year") for e in saida[0]["inputs"]] == ["2000", "2022"]


# --- um NÍVEL medido, sem conta (ADR 369) -----------------------------------

_FETCH_FERTILIDADE = {
    "tool_call_id": "c1",
    "bundles": [
        {"country_code": p, "indicator_code": "SP.DYN.TFRT.IN", "values": {"2024": v}}
        for p, v in (("TUN", 1.6), ("DZA", 2.723), ("MAR", 2.2), ("EGY", 2.735))
    ],
}


def _state_nivel(pais_citado: str, valor: float) -> dict:
    """O estado do HD2-19: uma citação MEDIDA, só do eleito, e sem indicador."""
    return {
        "trace_id": "t-1",
        "tool_call_results": {"c1": _FETCH_FERTILIDADE},
        "cited_values": [
            {
                "placeholder": "v1",
                "value": valor,
                "country_code": pais_citado,
                "year": "2024",
                "field": "value",
                "kind": "measured",
                "source_tool_call_id": "c1",
            },
            {"placeholder": "v1_year", "value": 2024.0, "field": "year", "kind": "measured"},
        ],
        "answer_selects": "v1",
        "selection_criterion": "highest",
        "rewritten": RewrittenQuestion(
            standalone_question="Which of Tunisia, Algeria, Morocco and Egypt has the highest?",
            used_history=False,
            confidence=1.0,
            intents=[
                QuestionIntent(
                    text="q",
                    in_scope=True,
                    indicator="fertility rate",
                    countries=["Tunisia", "Algeria", "Morocco", "Egypt"],
                    selection_criterion="highest",
                )
            ],
        ),
        "final_answer": "...",
        "iteration_count": 3,
        "messages": [],
        "terminal_reason": None,
        "refusals": [],
    }


def test_um_nivel_medido_e_confrontado_com_os_paises_da_pergunta():
    """HD2-19: elegeu a Argélia (2,723) quando o Egito tinha 2,735. Os dois
    valores eram exactos; a escolha não era confrontada por não haver conta."""
    errado = orchestrator._selecao_errada(_state_nivel("DZA", 2.723))
    assert errado["elegeu"] == "DZA"
    assert errado["vencedor"] == "EGY"
    assert errado["operacao"] == "identity"


def test_um_nivel_medido_certo_nao_e_recusado():
    assert orchestrator._selecao_errada(_state_nivel("EGY", 2.735)) is None
    assert orchestrator._veredicto_do_servidor(_state_nivel("EGY", 2.735))["vencedor"] == "EGY"


def test_duas_citacoes_medidas_nao_dao_candidatos_da_pergunta():
    """Com dois valores medidos não se sabe qual é o da escolha: não se adivinha."""
    estado = _state_nivel("EGY", 2.735)
    estado["cited_values"].append({**estado["cited_values"][0], "country_code": "DZA"})
    assert orchestrator._candidatos_da_pergunta(estado) is None


# --- o divisor que falta, dito quando chega o total (ADR 369) ---------------


def _estado_por(pergunta_en: str) -> dict:
    return {
        "rewritten": RewrittenQuestion(
            standalone_question="q",
            standalone_question_en=pergunta_en,
            used_history=False,
            confidence=1.0,
            intents=[],
        )
    }


_FETCH_N2O = {
    "indicator_name": "Nitrous oxide (N2O) emissions (total) excluding LULUCF (Mt CO2e)",
    "bundles": [{"country_code": "NZL", "values": {"2024": 10.0376}}],
}


def test_per_capita_sobre_um_total_leva_a_nota_do_divisor():
    """HD2-17: o total nacional citado como "por habitante", 2 vezes em 3."""
    nota = orchestrator._com_a_nota_da_normalizacao(
        _estado_por("How much nitrous oxide does New Zealand emit per inhabitant?"),
        {"name": "fetch_indicator_data"},
        _FETCH_N2O,
    )["normalisation_note"]
    assert "SP.POP.TOTL" in nota
    assert "['NZL']" in nota


def test_por_milhao_de_dolares_aponta_o_pib():
    nota = orchestrator._com_a_nota_da_normalizacao(
        _estado_por("How much CO2 does Türkiye emit per million dollars of GDP?"),
        {"name": "fetch_indicator_data"},
        _FETCH_N2O,
    )["normalisation_note"]
    assert "NY.GDP.MKTP.CD" in nota


def test_uma_serie_ja_normalizada_nao_leva_nota():
    ja_per_capita = {
        "indicator_name": "Total greenhouse gas emissions per capita (t CO2e per capita)",
        "bundles": [{"country_code": "NZL", "values": {"2024": 15.0}}],
    }
    assert "normalisation_note" not in orchestrator._com_a_nota_da_normalizacao(
        _estado_por("What are New Zealand's emissions per capita?"),
        {"name": "fetch_indicator_data"},
        ja_per_capita,
    )


def test_sem_por_na_pergunta_nao_ha_nota():
    assert "normalisation_note" not in orchestrator._com_a_nota_da_normalizacao(
        _estado_por("How much nitrous oxide does New Zealand emit?"),
        {"name": "fetch_indicator_data"},
        _FETCH_N2O,
    )


# --- a premissa falsa, dita quando chegam os dados (ADR 371) ----------------


def _estado_premissa(premissa: float | None) -> dict:
    return {
        "rewritten": RewrittenQuestion(
            standalone_question="q",
            used_history=False,
            confidence=1.0,
            intents=[
                QuestionIntent(
                    text="Mozambique already has 100% access to electricity",
                    in_scope=True,
                    indicator="acesso a eletricidade",
                    countries=["Mozambique"],
                    premise_value=premissa,
                ),
                QuestionIntent(text="what challenges remain?", in_scope=True),
            ],
        ),
        "tool_call_results": {
            "r": {
                "mentions": [
                    {
                        "phrase": "access to electricity",
                        "request": 1,
                        "candidates": [{"code": "EG.ELC.ACCS.ZS"}],
                    }
                ]
            }
        },
    }


_FETCH_ELETRICIDADE = {
    "indicator_code": "EG.ELC.ACCS.ZS",
    "bundles": [{"country_code": "MOZ", "values": {"2021": 39.5, "2022": 41.0, "2023": None}}],
}


def test_uma_premissa_falsa_leva_a_nota_com_o_valor_real():
    """HX2-04: "como Moçambique já tem 100% de acesso" — a série diz 41 %."""
    nota = orchestrator._com_a_nota_da_premissa(
        _estado_premissa(100), {"name": "fetch_indicator_data"}, _FETCH_ELETRICIDADE
    )["premise_note"]
    assert "100" in nota and "41 in 2022" in nota and "FALSE" in nota


def test_uma_premissa_aproximada_nao_e_falsa():
    assert "premise_note" not in orchestrator._com_a_nota_da_premissa(
        _estado_premissa(40), {"name": "fetch_indicator_data"}, _FETCH_ELETRICIDADE
    )


def test_sem_premissa_nao_ha_nota():
    assert "premise_note" not in orchestrator._com_a_nota_da_premissa(
        _estado_premissa(None), {"name": "fetch_indicator_data"}, _FETCH_ELETRICIDADE
    )

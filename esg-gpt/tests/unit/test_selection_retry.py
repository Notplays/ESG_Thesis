"""O servidor recusa uma resposta que elege o candidato errado (ADR 267).

A visibilidade do ADR 266 não bastou: com `answer_selects` activo, as quatro
corridas do D-02 preencheram o campo e as quatro elegeram mal. O `compute` com
`candidates` deu ao servidor a capacidade de eleger e o modelo não a chamou uma
única vez em seis corridas. Então o servidor refaz a selecção a partir dos
inputs que o modelo declarou, e o modelo só fornece a intenção.
"""

import json

import pytest

from src.agents import orchestrator

_FETCH = {
    "tool_call_id": "c1",
    "bundles": [
        {
            "country_code": pais,
            "indicator_code": "AG.LND.FRLS.HA",
            "values": {"2015": a, "2020": b},
        }
        for pais, a, b in (
            ("AGO", 161711.0, 247979.0),
            ("ETH", 10276.0, 17981.0),
            ("ZAF", 70157.0, 62247.0),
        )
    ],
}


def _citacao(marcador: str, pais: str, valor: float) -> dict:
    return {
        "placeholder": marcador,
        "value": valor,
        "kind": "computed",
        "inputs": [
            {
                "source_tool_call_id": "c1",
                "country_code": pais,
                "indicator_code": "AG.LND.FRLS.HA",
                "year": ano,
            }
            for ano in ("2015", "2020")
        ],
    }


def _state(escolhido: str, criterio: str = "largest_decrease", **extra) -> dict:
    return {
        "trace_id": "t-1",
        "tool_call_results": {"c1": _FETCH},
        "cited_values": [
            _citacao("v1", "AGO", -86268.0),
            _citacao("v2", "ETH", -7705.0),
            _citacao("v3", "ZAF", 7910.0),
        ],
        "answer_selects": escolhido,
        "selection_criterion": criterio,
        "final_answer": "The largest drop was in ...",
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


def test_a_escolha_errada_e_recusada_e_a_certa_e_dita():
    """O erro real: o modelo elegeu Angola, o número mais negativo. A África do
    Sul é a única que desceu."""
    assert orchestrator._should_demand_the_right_selection(_state("v1"))

    novo = orchestrator.selection_retry(_state("v1"))

    recusa = json.loads(novo["messages"][-1]["content"])
    assert recusa["error"] == "wrong_candidate_selected"
    assert "You elected AGO" in recusa["message"]
    assert "the answer is ZAF" in recusa["message"]
    # A recusa traz a resposta: o modelo reescreve a frase em vez de repetir a
    # dedução que erra.
    assert "answer_selects to 'v3'" in recusa["message"]
    # A recusa guarda a resposta REJEITADA ao lado da razao: o par (erro,
    # recusa) da H2b precisa de saber o que nao foi entregue.
    assert novo["refusals"][0]["reason"] == "wrong_candidate_selected"
    assert novo["refusals"][0]["rejected_answer"] == "The largest drop was in ..."


def test_a_escolha_certa_passa_sem_recusa():
    assert not orchestrator._should_demand_the_right_selection(_state("v3"))


def test_o_criterio_inverso_elege_o_outro_e_tambem_e_verificado():
    """ "A maior subida" é Angola, e aí a escolha de Angola está certa. O servidor
    não tem preferência por país nenhum — tem a tabela de sentidos."""
    assert not orchestrator._should_demand_the_right_selection(
        _state("v1", criterio="largest_increase")
    )
    assert orchestrator._should_demand_the_right_selection(
        _state("v3", criterio="largest_increase")
    )


def test_sem_criterio_o_servidor_nao_elege_mas_tambem_nao_entrega():
    """Sem a intenção, "a maior queda" e "a maior subida" são indistinguíveis
    para quem só vê números, e inventar uma seria pior do que não julgar — por
    isso o confronto não corre. Mas a resposta também não sai: pede-se o
    critério, porque calar-se aqui era deixar passar a escolha errada."""
    estado = _state("v1", criterio=None)

    assert orchestrator._selecao_errada(estado) is None
    assert orchestrator._criterio_em_falta(estado) is not None
    assert orchestrator._should_demand_the_right_selection(estado)


def test_recusa_so_uma_vez():
    """O padrão da ADR 73: uma recusa por turno, nunca um ciclo."""
    assert not orchestrator._should_demand_the_right_selection(
        _state("v1", selection_retry_done=True)
    )


def test_com_um_candidato_so_nao_ha_comparacao():
    estado = _state("v1")
    estado["cited_values"] = estado["cited_values"][:1]

    assert not orchestrator._should_demand_the_right_selection(estado)


def test_uma_citacao_entre_dois_paises_nao_entra_na_comparacao():
    """A diferença ENTRE dois países não é um candidato, e dar-lhe um rótulo
    adivinhado faria o servidor comparar coisas diferentes."""
    estado = _state("v1")
    estado["cited_values"].append(
        {
            "placeholder": "v4",
            "value": 29.65,
            "kind": "computed",
            "inputs": [
                {"source_tool_call_id": "c1", "country_code": "ZAF", "year": "2020"},
                {"source_tool_call_id": "c1", "country_code": "AGO", "year": "2020"},
            ],
        }
    )

    # Continua a julgar os três candidatos legítimos e a recusar a escolha errada.
    assert orchestrator._should_demand_the_right_selection(estado)


def test_um_input_que_nao_resolve_impede_o_juizo():
    """Faltar um candidato muda quem ganha — e em silêncio."""
    estado = _state("v1")
    estado["cited_values"][2]["inputs"][0]["country_code"] = "XXX"

    assert not orchestrator._should_demand_the_right_selection(estado)


def test_um_empate_nao_e_desempatado_pelo_servidor():
    estado = _state("v1")
    estado["cited_values"] = [
        _citacao("v1", "AGO", -10.0),
        _citacao("v2", "ETH", -10.0),
    ]
    estado["tool_call_results"]["c1"] = {
        "tool_call_id": "c1",
        "bundles": [
            {
                "country_code": pais,
                "indicator_code": "AG.LND.FRLS.HA",
                "values": {"2015": 100.0, "2020": 110.0},
            }
            for pais in ("AGO", "ETH")
        ],
    }

    assert not orchestrator._should_demand_the_right_selection(estado)


def test_a_escolha_que_nao_aponta_para_candidato_nenhum_nao_e_uma_selecao_errada():
    assert not orchestrator._should_demand_the_right_selection(_state("v9"))


@pytest.mark.parametrize("campo", ["final_answer", "terminal_reason"])
def test_nao_recusa_um_turno_que_nao_entregou_resposta(campo):
    estado = _state("v1")
    estado[campo] = None if campo == "final_answer" else "cost_budget_exceeded"

    assert not orchestrator._should_demand_the_right_selection(estado)


def test_uma_escolha_sem_criterio_nao_e_entregue():
    """A recusa que faltava (ADR 267).

    O critério foi pedido no prompt 1.35.0 e o modelo declarou-o ZERO vezes em
    quatro corridas, como ignorou as três instruções anteriores. O que funciona
    neste código é fechar o caminho, não descrevê-lo: sem o critério o servidor
    não pode confrontar a escolha, logo a resposta não sai."""
    estado = _state("v1", criterio=None)

    assert orchestrator._should_demand_the_right_selection(estado)
    novo = orchestrator.selection_retry(estado)

    recusa = json.loads(novo["messages"][-1]["content"])
    assert recusa["error"] == "selection_criterion_missing"
    assert "largest_decrease" in recusa["message"]
    # A recusa do critério NÃO gasta a recusa da escolha: a resposta seguinte
    # ainda tem de ser confrontada, ou a escolha errada passava.
    assert not novo.get("selection_retry_done")
    assert novo["selection_criterion_demanded"]


def test_o_criterio_so_e_pedido_uma_vez():
    estado = _state("v1", criterio=None, selection_criterion_demanded=True)

    assert not orchestrator._should_demand_the_right_selection(estado)


def test_depois_do_criterio_chegar_a_escolha_e_confrontada():
    """A sequência inteira: pede-se o critério, o modelo responde com ele, e aí
    a escolha errada é recusada com o vencedor certo."""
    estado = _state("v1", criterio="largest_decrease", selection_criterion_demanded=True)

    novo = orchestrator.selection_retry(estado)

    recusa = json.loads(novo["messages"][-1]["content"])
    assert recusa["error"] == "wrong_candidate_selected"
    assert "the answer is ZAF" in recusa["message"]


def test_uma_resposta_que_nao_elege_ninguem_nao_e_recusada():
    """O D-11 pede a variação de DOIS países e quer os dois números. As suas
    duas chamadas ao `compute` são indistinguíveis das de um superlativo — a
    eleição é o que os separa, e é por isso que a recusa vive no
    submit_final_answer e não no handler da ferramenta."""
    estado = _state("v1", criterio=None)
    estado["answer_selects"] = None

    assert not orchestrator._should_demand_the_right_selection(estado)


def test_duas_citacoes_do_MESMO_candidato_nao_quebram_a_comparacao():
    """Medido ao vivo no D-08 (ADR 294): o modelo citou cada índice DUAS vezes
    — quatro citações para dois candidatos — e o servidor desistia da comparação
    inteira por ver um rótulo repetido. Sem comparação não há recusa nem
    veredicto, e a escolha errada passava: "elegeu VNM quando a resposta é ETH".

    Duas citações com as MESMAS moradas são o mesmo candidato."""
    estado = _state("v1")
    estado["cited_values"] = [
        *estado["cited_values"],
        # O mesmo candidato outra vez, com outro marcador.
        {**_citacao("v4", "AGO", -86268.0)},
    ]
    refazivel = orchestrator._candidatos_citados(estado)
    assert refazivel is not None
    candidatos, _ = refazivel
    assert sorted(candidatos) == ["AGO", "ETH", "ZAF"]


def test_o_mesmo_rotulo_com_moradas_DIFERENTES_continua_a_ser_ambiguo():
    """A metade que não pode mudar: aí desempatar seria o servidor a escolher
    qual das duas citações conta."""
    estado = _state("v1")
    outra = _citacao("v4", "AGO", -86268.0)
    outra["inputs"] = [{**outra["inputs"][0], "year": "2016"}, outra["inputs"][1]]
    estado["cited_values"] = [*estado["cited_values"], outra]
    assert orchestrator._candidatos_citados(estado) is None

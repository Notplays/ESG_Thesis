"""O servidor recusa uma resposta que elege o candidato errado (ADR 267).

A visibilidade do ADR 266 não bastou: com `answer_selects` activo, as quatro
corridas do D-02 preencheram o campo e as quatro elegeram mal. O `compute` com
`candidates` deu ao servidor a capacidade de eleger e o modelo não a chamou uma
única vez em seis corridas. Então o servidor refaz a selecção a partir dos
inputs que o modelo declarou, e o modelo só fornece a intenção.
"""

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

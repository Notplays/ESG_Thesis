"""ADR 338 — as explicações dos outros indicadores buscados, encadeadas pelo servidor."""

import json

from src.agents import orchestrator


def _chamada(nome: str, codigo: str, id_: str) -> dict:
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": id_,
                "type": "function",
                "function": {"name": nome, "arguments": json.dumps({"indicator_code": codigo})},
            }
        ],
    }


def _estado(*chamadas: dict) -> dict:
    return {"trace_id": "t-d10", "messages": [{"role": "system", "content": "Q"}, *chamadas]}


_FETCHES = [
    _chamada("fetch_indicator_data", c, f"pre-f{i}")
    for i, c in enumerate(["GOV_WGI_VA.EST", "GOV_WGI_PV.EST", "GOV_WGI_CC.EST"])
]


def test_sem_o_modelo_pedir_uma_explicacao_nada_e_encadeado():
    assert orchestrator._explicacoes_encadeadas(_estado(*_FETCHES)) is None


def test_depois_da_primeira_seguem_as_outras_uma_a_uma():
    estado = _estado(*_FETCHES, _chamada("explain_indicator", "GOV_WGI_VA.EST", "m1"))
    seguinte = orchestrator._explicacoes_encadeadas(estado)
    assert seguinte["name"] == "explain_indicator"
    assert seguinte["arguments"] == {"indicator_code": "GOV_WGI_PV.EST"}
    estado["messages"].append(_chamada("explain_indicator", "GOV_WGI_PV.EST", seguinte["id"]))
    assert orchestrator._explicacoes_encadeadas(estado)["arguments"] == {
        "indicator_code": "GOV_WGI_CC.EST"
    }
    estado["messages"].append(_chamada("explain_indicator", "GOV_WGI_CC.EST", "x"))
    assert orchestrator._explicacoes_encadeadas(estado) is None


def test_os_ids_sao_distintos():
    um = orchestrator._explicacoes_encadeadas(
        _estado(*_FETCHES, _chamada("explain_indicator", "GOV_WGI_VA.EST", "m1"))
    )
    dois = orchestrator._explicacoes_encadeadas(
        _estado(
            *_FETCHES,
            _chamada("explain_indicator", "GOV_WGI_VA.EST", "m1"),
            _chamada("explain_indicator", "GOV_WGI_PV.EST", "m2"),
        )
    )
    assert um["id"] != dois["id"]


def test_desligado_no_braco_react(monkeypatch):
    monkeypatch.setattr(orchestrator, "PREFETCH_MODE", "off")
    estado = _estado(*_FETCHES, _chamada("explain_indicator", "GOV_WGI_VA.EST", "m1"))
    assert orchestrator._explicacoes_encadeadas(estado) is None

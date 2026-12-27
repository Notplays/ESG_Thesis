"""ADR 460 — o servidor chama o `explain_indicator` quando o pedido traz `asks_about`."""

import json
from types import SimpleNamespace

from src.agents import orchestrator
from src.models.contracts import QuestionIntent


def _resolucao(mencoes: list[dict], id_: str = "t-x-pre-r") -> list[dict]:
    return [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": id_,
                    "type": "function",
                    "function": {"name": "resolve_indicators_in_question", "arguments": "{}"},
                }
            ],
        }
    ], {id_: {"mentions": mencoes}}


def _estado(intents: list[QuestionIntent], mencoes: list[dict] | None, extra=()) -> dict:
    mensagens, resultados = _resolucao(mencoes) if mencoes is not None else ([], {})
    return {
        "trace_id": "t-x",
        "rewritten": SimpleNamespace(intents=intents),
        "messages": [{"role": "system", "content": "Q"}, *mensagens, *extra],
        "tool_call_results": resultados,
    }


def _explicacao(codigo: str, id_: str) -> dict:
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": id_,
                "type": "function",
                "function": {
                    "name": "explain_indicator",
                    "arguments": json.dumps({"indicator_code": codigo}),
                },
            }
        ],
    }


_CC = {
    "phrase": "Control of Corruption",
    "confident": True,
    "request": 1,
    "candidates": [{"code": "GOV_WGI_CC.EST"}],
}
_GE = {
    "phrase": "Government Effectiveness",
    "confident": True,
    "request": 1,
    "candidates": [{"code": "GOV_WGI_GE.EST"}],
}


def _sobre(indicador: str = "Control of Corruption") -> QuestionIntent:
    return QuestionIntent(text="q", in_scope=True, indicator=indicador, asks_about=["definition"])


def test_a_question_about_the_indicator_gets_the_catalog_without_the_model():
    chamada = orchestrator._explicacao_pedida(_estado([_sobre()], [_CC]))
    assert chamada["name"] == "explain_indicator"
    assert chamada["arguments"] == {"indicator_code": "GOV_WGI_CC.EST"}
    assert "-pre-" in chamada["id"]


def test_it_waits_for_the_resolution():
    assert orchestrator._explicacao_pedida(_estado([_sobre()], None)) is None


def test_without_asks_about_the_model_decides():
    valores = QuestionIntent(text="q", in_scope=True, indicator="Control of Corruption")
    assert orchestrator._explicacao_pedida(_estado([valores], [_CC])) is None


def test_two_indicators_one_per_iteration_then_stops():
    estado = _estado([_sobre()], [_CC, _GE])
    primeira = orchestrator._explicacao_pedida(estado)
    assert primeira["arguments"]["indicator_code"] == "GOV_WGI_CC.EST"
    estado["messages"].append(_explicacao("GOV_WGI_CC.EST", primeira["id"]))
    segunda = orchestrator._explicacao_pedida(estado)
    assert segunda["arguments"]["indicator_code"] == "GOV_WGI_GE.EST"
    assert segunda["id"] != primeira["id"]
    estado["messages"].append(_explicacao("GOV_WGI_GE.EST", segunda["id"]))
    assert orchestrator._explicacao_pedida(estado) is None


def test_an_ambiguous_indicator_waits_for_the_clarification():
    ambiguo = {
        "phrase": "tree cover loss",
        "confident": False,
        "request": 1,
        "candidates": [{"code": "AG.LND.FRLS.HA"}, {"code": "AG.LND.PFLS.HA"}],
    }
    assert orchestrator._explicacao_pedida(_estado([_sobre("tree cover loss")], [ambiguo])) is None
    escolha = {
        "role": "tool",
        "tool_call_id": "c",
        "content": json.dumps({"chosen_value": "AG.LND.FRLS.HA"}),
    }
    estado = _estado([_sobre("tree cover loss")], [ambiguo], extra=[escolha])
    assert orchestrator._explicacao_pedida(estado)["arguments"] == {
        "indicator_code": "AG.LND.FRLS.HA"
    }


def test_only_the_request_that_asks_about_the_indicator():
    valores = QuestionIntent(text="q", in_scope=True, indicator="GDP")
    pib = {"phrase": "GDP", "confident": True, "request": 1, "candidates": [{"code": "NY.GDP"}]}
    cc = {**_CC, "request": 2}
    chamada = orchestrator._explicacao_pedida(_estado([valores, _sobre()], [pib, cc]))
    assert chamada["arguments"] == {"indicator_code": "GOV_WGI_CC.EST"}


def test_after_the_model_acts_the_path_is_its_own():
    feita = _explicacao("GOV_WGI_GE.EST", "call_modelo")
    assert orchestrator._explicacao_pedida(_estado([_sobre()], [_CC], extra=[feita])) is None

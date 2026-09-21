"""Contabilidade de tokens por pedido (ADR 127).

A coluna `audit_log.token_usage` existia desde o início e nenhum evento a
preenchia. Sem estes números, a decomposição de custo da §7.2 e qualquer
comparação de preço entre modelos são estimativas.
"""

from src.tools import token_meter


def _uso(prompt: int, completion: int = 0, cached: int = 0) -> dict:
    return {"prompt_tokens": prompt, "completion_tokens": completion, "cached_tokens": cached}


def test_the_breakdown_says_which_step_costs():
    token_meter.start()
    token_meter.record(step="tool_choice", model="m", prompt_version="p:1", usage=_uso(4800, 30))
    token_meter.record(step="tool_choice", model="m", prompt_version="p:1", usage=_uso(6200, 25))
    token_meter.record(step="report", model="m", prompt_version="r:1", usage=_uso(900, 120))

    resumo = token_meter.summary()

    assert resumo["calls"] == 3
    assert resumo["prompt_tokens"] == 11900
    assert resumo["by_step"]["tool_choice"]["calls"] == 2
    assert resumo["by_step"]["tool_choice"]["prompt_tokens"] == 11000
    assert resumo["by_step"]["report"]["prompt_tokens"] == 900


def test_cached_tokens_are_counted_apart():
    """Entrada em cache tem outro preço — somá-la à entrada normal faria a
    comparação de custo mentir."""
    token_meter.start()
    token_meter.record(step="s", model="m", prompt_version="p:1", usage=_uso(1000, 10, cached=900))

    assert token_meter.summary()["cached_tokens"] == 900


def test_recording_outside_a_request_is_a_no_op():
    """A contabilidade nunca pode ser a razão pela qual um turno falha — um
    script ou um teste que chame o modelo sem `start()` não rebenta."""
    token_meter._calls.set(None)

    token_meter.record(step="s", model="m", prompt_version="p:1", usage=_uso(10))

    assert token_meter.summary() == {
        "calls": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "cached_tokens": 0,
        "by_step": {},
    }

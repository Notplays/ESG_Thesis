"""Contabilidade de tokens por pedido.

A `audit_log` tem uma coluna `token_usage` desde o início e nenhum evento a
preenchia — medido: zero linhas. Sem isto, a decomposição de custo que a
§7.2 pede e qualquer comparação de preço entre modelos são estimativas.

Acumula-se num ContextVar, pelo mesmo mecanismo que o `trace_id` do
logging: quem faz a chamada ao modelo (src/tools/llm.py, llm_agent.py) tem
o `usage` mas não tem o trace; quem tem o trace não vê o `usage`. O
ContextVar é o que liga os dois sem passar um parâmetro por sete camadas.
"""

from contextvars import ContextVar

_calls: ContextVar[list[dict] | None] = ContextVar("llm_calls", default=None)


def start() -> None:
    """Começa a contar neste contexto. Idempotente por pedido."""
    _calls.set([])


def record(*, step: str, model: str, prompt_version: str, usage: dict) -> None:
    """Regista uma chamada. Fora de um pedido instrumentado não faz nada —
    a contabilidade nunca pode ser a razão pela qual um turno falha."""
    atual = _calls.get()
    if atual is None:
        return
    atual.append(
        {
            "step": step,
            "model": model,
            "prompt_version": prompt_version,
            "prompt_tokens": usage.get("prompt_tokens", 0),
            "completion_tokens": usage.get("completion_tokens", 0),
            "cached_tokens": usage.get("cached_tokens", 0),
        }
    )


def summary() -> dict:
    """Totais mais a decomposição por passo — é a decomposição que permite
    dizer QUAL passo custa, e não só quanto custou o turno."""
    chamadas = _calls.get() or []
    por_passo: dict[str, dict[str, int]] = {}
    for c in chamadas:
        alvo = por_passo.setdefault(
            c["step"], {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": 0}
        )
        alvo["calls"] += 1
        for campo in ("prompt_tokens", "completion_tokens", "cached_tokens"):
            alvo[campo] += c[campo]
    return {
        "calls": len(chamadas),
        "prompt_tokens": sum(c["prompt_tokens"] for c in chamadas),
        "completion_tokens": sum(c["completion_tokens"] for c in chamadas),
        "cached_tokens": sum(c["cached_tokens"] for c in chamadas),
        "by_step": por_passo,
    }

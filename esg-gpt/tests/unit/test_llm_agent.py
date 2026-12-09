"""Unit tests for src/tools/llm_agent.py — the tool-calling equivalent of
src/tools/llm.py's complete(), plus the retry behavior for a live-confirmed
Groq quirk (see the module docstring for details).
"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import openai
import pytest

from src.tools import llm_agent


def _bad_request_error(code: str) -> openai.BadRequestError:
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    body = {"message": "boom", "type": "invalid_request_error", "code": code}
    response = httpx.Response(400, request=request, json={"error": body})
    return openai.BadRequestError("boom", response=response, body=body)


def _fake_response(tool_name: str = "submit_final_answer") -> SimpleNamespace:
    tool_call = SimpleNamespace(
        id="call_1", function=SimpleNamespace(name=tool_name, arguments="{}")
    )
    message = SimpleNamespace(tool_calls=[tool_call])
    choice = SimpleNamespace(message=message)
    usage = SimpleNamespace(prompt_tokens=1, completion_tokens=1, total_tokens=2)
    return SimpleNamespace(choices=[choice], usage=usage, model="mock-model")


@pytest.mark.asyncio
async def test_agent_step_retries_transient_tool_use_failed_then_succeeds():
    """Achado ao vivo: Groq às vezes gera sintaxe de function-call
    malformada e devolve 400 tool_use_failed — re-tentar o MESMO pedido
    tipicamente produz sintaxe válida da vez seguinte."""
    create = AsyncMock(side_effect=[_bad_request_error("tool_use_failed"), _fake_response()])
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

    with patch.object(llm_agent, "get_client", return_value=(client, "mock-model")):
        turn = await llm_agent.agent_step([], tools=[], prompt_version="v1")

    assert turn.tool_call.name == "submit_final_answer"
    assert create.await_count == 2


@pytest.mark.asyncio
async def test_agent_step_reraises_non_transient_bad_request_immediately():
    """Um 400 que não é tool_use_failed (ex. esquema de ferramenta
    realmente inválido) nunca é re-tentado — re-tentar não mudaria nada."""
    error = _bad_request_error("invalid_schema")
    create = AsyncMock(side_effect=error)
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

    with (
        patch.object(llm_agent, "get_client", return_value=(client, "mock-model")),
        pytest.raises(openai.BadRequestError),
    ):
        await llm_agent.agent_step([], tools=[], prompt_version="v1")

    assert create.await_count == 1


@pytest.mark.asyncio
async def test_agent_step_raises_timeout_error_when_tool_use_failed_persists():
    create = AsyncMock(side_effect=_bad_request_error("tool_use_failed"))
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

    with (
        patch.object(llm_agent, "get_client", return_value=(client, "mock-model")),
        pytest.raises(TimeoutError),
    ):
        await llm_agent.agent_step([], tools=[], prompt_version="v1")

    assert create.await_count == llm_agent.RETRY_ATTEMPTS


def test_assistant_tool_call_message_always_sets_content_none():
    message = llm_agent.assistant_tool_call_message(
        llm_agent.ToolCallRequest(id="call_1", name="fetch_indicator_data", arguments={"x": 1})
    )
    assert message["content"] is None
    assert message["tool_calls"][0]["function"]["arguments"] == '{"x": 1}'


@pytest.mark.asyncio
async def test_nuls_in_the_model_arguments_are_dropped_before_they_reach_the_state():
    """Observado na primeira corrida completa do arnês (ADR 182): o caso M-06
    morreu com `UntranslatableCharacter` DEPOIS de a resposta estar escrita. A
    ADR 179 limpou os RESULTADOS das ferramentas e a fronteira do estado; faltava
    esta — o `answer_text` é escrito pelo MODELO e entra no estado por aqui."""
    argumentos = json.dumps(
        {"answer_text": "A resposta\u0000 com um NUL", "cited_values": [{"note": "x\u0000"}]}
    )
    resposta = _fake_response()
    resposta.choices[0].message.tool_calls[0].function.arguments = argumentos
    create = AsyncMock(return_value=resposta)
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

    with patch.object(llm_agent, "get_client", return_value=(client, "mock-model")):
        turn = await llm_agent.agent_step(
            [{"role": "user", "content": "…"}],
            tools=[],
            prompt_version="orchestrator_system:1.20.0",
        )

    assert turn.tool_call.arguments["answer_text"] == "A resposta com um NUL"
    assert turn.tool_call.arguments["cited_values"][0]["note"] == "x"


def test_the_retry_delay_prefers_what_the_server_says():
    """O `Retry-After` de um 429 é informação que não temos de adivinhar. O
    backoff genérico esperava 1 segundo para um limite POR MINUTO e desistia à
    segunda tentativa: medido (ADR 182), 26 respostas 429 numa corrida de 16
    casos e sete turnos `degraded` — nenhum deles uma falha a responder."""
    from src.tools import llm

    class _Resposta:
        headers = {"retry-after": "7"}

    exc = SimpleNamespace(response=_Resposta())
    assert llm.retry_delay(exc, 1) == 7.0

    # Sem cabeçalho, backoff exponencial — e não 1 segundo.
    assert llm.retry_delay(SimpleNamespace(response=None), 1) == 2.0
    assert llm.retry_delay(SimpleNamespace(response=None), 3) == 8.0

    # Um cabeçalho absurdo não prende o pedido indefinidamente.
    class _Absurda:
        headers = {"retry-after": "99999"}

    assert llm.retry_delay(SimpleNamespace(response=_Absurda()), 1) == (
        llm.RATE_LIMIT_MAX_SLEEP_SECONDS
    )


def test_a_rate_limit_gets_its_own_attempt_budget():
    """Esperar que a janela do minuto role é razoável; insistir num erro de rede
    cinco vezes não é."""
    import httpx
    import openai

    from src.tools import llm

    resposta = httpx.Response(429, request=httpx.Request("POST", "http://x"))
    limite = openai.RateLimitError("rate", response=resposta, body=None)

    assert llm.attempts_for(limite) == llm.RATE_LIMIT_ATTEMPTS
    assert llm.attempts_for(openai.APIConnectionError(request=resposta.request)) == (
        llm.RETRY_ATTEMPTS
    )
    assert llm.RATE_LIMIT_ATTEMPTS > llm.RETRY_ATTEMPTS


@pytest.mark.asyncio
async def test_a_timeout_retry_says_which_error_and_uses_the_short_ceiling(caplog):
    """ADR 431: um passo pendurado custava 30 s antes da repetição, e o log não
    dizia que tinha sido o limite de tempo."""
    request = httpx.Request("POST", "https://example.invalid/v1/chat/completions")
    create = AsyncMock(side_effect=[openai.APITimeoutError(request=request), _fake_response()])
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

    with (
        patch.object(llm_agent, "get_client", return_value=(client, "mock-model")),
        patch("asyncio.sleep", AsyncMock()),
        caplog.at_level("WARNING", logger="src.tools.llm_agent"),
    ):
        await llm_agent.agent_step([], tools=[], prompt_version="v1")

    assert create.await_args_list[0].kwargs["timeout"] == 15.0
    retry = next(r for r in caplog.records if r.getMessage() == "agent_step_retry")
    assert retry.error == "APITimeoutError"

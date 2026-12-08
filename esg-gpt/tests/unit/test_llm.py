"""Unit tests for src/tools/llm.py (Fase 2.2, IMPLEMENTATION_PLAN.md).

Mocks the openai.AsyncOpenAI client entirely — no real Groq/Foundry calls.
Per CLAUDE.md testing discipline: "Unit tests mock LLM calls."
"""

import inspect
from unittest.mock import AsyncMock, MagicMock, patch

import openai
import pytest
from pydantic import BaseModel

from src.tools import llm


class _FakeAnswer(BaseModel):
    value: int


def _fake_response(content: str, model: str = "llama-3.3-70b-versatile", cached: int | None = None):
    resp = MagicMock()
    resp.model = model
    resp.choices = [MagicMock(message=MagicMock(content=content))]
    resp.usage = MagicMock(prompt_tokens=10, completion_tokens=5, total_tokens=15)
    # O Groq não envia prompt_tokens_details; o Azure envia.
    resp.usage.prompt_tokens_details = None if cached is None else MagicMock(cached_tokens=cached)
    return resp


def _fake_tool_response():
    resp = MagicMock()
    resp.model = "gpt-5-mini-2025-08-07"
    msg = MagicMock(tool_calls=None, content=None)
    resp.choices = [MagicMock(message=msg)]
    resp.usage = MagicMock(prompt_tokens=10, completion_tokens=5, total_tokens=15)
    resp.usage.prompt_tokens_details = MagicMock(cached_tokens=0)
    return resp


@pytest.fixture(autouse=True)
def _reset_client_cache():
    llm._client = None
    llm._model = None
    yield
    llm._client = None
    llm._model = None


@pytest.fixture
def _groq_env(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
    monkeypatch.setenv("LLM_MODEL", "llama-3.3-70b-versatile")
    monkeypatch.setenv("GROQ_API_KEY", "test-key")


def test_provider_config_groq(_groq_env):
    base_url, api_key, model = llm._provider_config()
    assert base_url == "https://api.groq.com/openai/v1"
    assert api_key == "test-key"
    assert model == "llama-3.3-70b-versatile"


def test_provider_config_azure_foundry(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "azure_foundry")
    monkeypatch.setenv("AZURE_FOUNDRY_ENDPOINT", "https://foundry.example/openai/v1")
    monkeypatch.setenv("AZURE_FOUNDRY_API_KEY", "foundry-key")
    monkeypatch.setenv("AZURE_FOUNDRY_EVAL_DEPLOYMENT", "gpt-5-mini-2025-08-07")
    base_url, api_key, model = llm._provider_config()
    assert base_url == "https://foundry.example/openai/v1"
    assert api_key == "foundry-key"
    assert model == "gpt-5-mini-2025-08-07"


def test_provider_config_unknown_provider(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "bedrock")
    with pytest.raises(ValueError, match="Unknown LLM_PROVIDER"):
        llm._provider_config()


@pytest.mark.asyncio
async def test_complete_returns_parsed_model_and_version(_groq_env):
    fake_client = MagicMock()
    fake_client.chat.completions.create = AsyncMock(return_value=_fake_response('{"value": 42}'))
    with patch("src.tools.llm.openai.AsyncOpenAI", return_value=fake_client):
        result = await llm.complete(
            "what is the answer?", response_model=_FakeAnswer, prompt_version="v1"
        )

    assert result.parsed == _FakeAnswer(value=42)
    assert result.model_version == "llama-3.3-70b-versatile"
    assert result.token_usage == {
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "total_tokens": 15,
        "cached_tokens": 0,
    }
    fake_client.chat.completions.create.assert_awaited_once()
    _, kwargs = fake_client.chat.completions.create.call_args
    assert kwargs["response_format"] == {"type": "json_object"}
    assert kwargs["model"] == "llama-3.3-70b-versatile"


@pytest.mark.asyncio
async def test_complete_reuses_cached_client_across_calls(_groq_env):
    fake_client = MagicMock()
    fake_client.chat.completions.create = AsyncMock(return_value=_fake_response('{"value": 1}'))
    with patch("src.tools.llm.openai.AsyncOpenAI", return_value=fake_client) as ctor:
        await llm.complete("q1", response_model=_FakeAnswer, prompt_version="v1")
        await llm.complete("q2", response_model=_FakeAnswer, prompt_version="v1")

    ctor.assert_called_once()


@pytest.mark.asyncio
async def test_complete_retries_on_timeout_then_succeeds(_groq_env):
    fake_client = MagicMock()
    fake_client.chat.completions.create = AsyncMock(
        side_effect=[
            openai.APITimeoutError(request=MagicMock()),
            _fake_response('{"value": 7}'),
        ]
    )
    with patch("src.tools.llm.openai.AsyncOpenAI", return_value=fake_client):
        result = await llm.complete("retry me", response_model=_FakeAnswer, prompt_version="v1")

    assert result.parsed == _FakeAnswer(value=7)
    assert fake_client.chat.completions.create.await_count == 2


@pytest.mark.asyncio
async def test_complete_raises_timeout_error_after_exhausting_retries(_groq_env):
    fake_client = MagicMock()
    fake_client.chat.completions.create = AsyncMock(
        side_effect=openai.APITimeoutError(request=MagicMock())
    )
    with (
        patch("src.tools.llm.openai.AsyncOpenAI", return_value=fake_client),
        pytest.raises(TimeoutError, match="unreachable after 2 attempts"),
    ):
        await llm.complete("q", response_model=_FakeAnswer, prompt_version="v1")

    assert fake_client.chat.completions.create.await_count == llm.RETRY_ATTEMPTS


@pytest.mark.asyncio
async def test_a_refused_schema_is_re_asked_with_the_errors(_groq_env):
    """Substituiu o teste que fixava o oposto (não repetir num ValidationError).

    A razão da inversão é evidência ao vivo (ADR 173): o gpt-5-mini devolveu
    `{"$comment": "..."}` onde o contrato pede uma string, o erro subiu pelo nó
    do grafo e matou o turno — 500 na fronteira. A §6.8 já previa re-asks; é
    isso que passa a acontecer, com a mensagem do erro de volta ao modelo."""
    fake_client = MagicMock()
    fake_client.chat.completions.create = AsyncMock(
        side_effect=[
            _fake_response('{"value": "not-an-int"}'),
            _fake_response('{"value": 7}'),
        ]
    )
    with patch("src.tools.llm.openai.AsyncOpenAI", return_value=fake_client):
        completion = await llm.complete("q", response_model=_FakeAnswer, prompt_version="v1")

    assert completion.parsed.value == 7
    assert fake_client.chat.completions.create.await_count == 2
    # O re-ask leva o que falhou: é exactamente o que o modelo precisa de saber.
    segunda = fake_client.chat.completions.create.await_args_list[1].kwargs["messages"]
    assert "did not match the schema" in segunda[-1]["content"]
    assert "not-an-int" in segunda[-2]["content"]


@pytest.mark.asyncio
async def test_a_schema_refused_to_the_end_raises_its_own_error(_groq_env):
    """Distinto de um timeout: o modelo respondeu, e o que falhou foi a FORMA.
    Confundi-los esconderia um problema de prompt atrás de um de rede."""
    fake_client = MagicMock()
    fake_client.chat.completions.create = AsyncMock(
        return_value=_fake_response('{"value": "not-an-int"}')
    )
    with (
        patch("src.tools.llm.openai.AsyncOpenAI", return_value=fake_client),
        pytest.raises(llm.SchemaRefused),
    ):
        await llm.complete("q", response_model=_FakeAnswer, prompt_version="v1")

    # Para nos re-asks, não nas tentativas de rede: um schema recusado três
    # vezes não se corrige à quarta.
    assert fake_client.chat.completions.create.await_count == llm.REASK_ATTEMPTS


@pytest.mark.asyncio
async def test_complete_does_not_retry_on_auth_error(_groq_env):
    fake_client = MagicMock()
    fake_client.chat.completions.create = AsyncMock(
        side_effect=openai.AuthenticationError(
            "bad key", response=MagicMock(status_code=401), body=None
        )
    )
    with (
        patch("src.tools.llm.openai.AsyncOpenAI", return_value=fake_client),
        pytest.raises(openai.AuthenticationError),
    ):
        await llm.complete("q", response_model=_FakeAnswer, prompt_version="v1")

    fake_client.chat.completions.create.assert_awaited_once()


def test_the_client_disables_the_sdk_own_retries(_groq_env):
    """ADR 104: the SDK's default of 2 ran UNDER our own RETRY_ATTEMPTS
    instead of replacing them — 2 x 3 x 10s per model call, inside a loop
    of up to 12 iterations. The retry policy belongs to this module, which
    is what logs it and decides what counts as transient."""
    client, _ = llm.get_client()

    assert client.max_retries == 0


def test_the_client_is_plain_unless_langsmith_tracing_is_on(_groq_env, monkeypatch):
    # ADR 415: with tracing off, nothing is wrapped and nothing leaves the VPS.
    monkeypatch.delenv("LANGSMITH_TRACING", raising=False)
    client, _ = llm.get_client()
    # The SDK's own bound method; LangSmith swaps it for a plain function.
    assert inspect.ismethod(client.chat.completions.create)


def test_the_client_is_wrapped_for_langsmith_when_tracing_is_on(_groq_env, monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setattr(llm, "_client", None)
    client, _ = llm.get_client()
    assert not inspect.ismethod(client.chat.completions.create)
    assert client.max_retries == 0


@pytest.mark.asyncio
async def test_a_transient_failure_backs_off_before_retrying(_groq_env):
    """Turning the SDK's retries off also removed the only backoff there
    was: our loop repeated with no pause at all, which walks straight back
    into a rate limit."""
    client = MagicMock()
    client.chat.completions.create = AsyncMock(
        side_effect=[
            openai.APITimeoutError(request=MagicMock()),
            _fake_response('{"value": 7}'),
        ]
    )
    slept: list[float] = []

    async def _sleep(seconds):
        slept.append(seconds)

    with (
        patch.object(llm, "get_client", return_value=(client, "m")),
        patch.object(llm.asyncio, "sleep", _sleep),
    ):
        result = await llm.complete("p", response_model=_FakeAnswer, prompt_version="v1")

    assert result.parsed.value == 7
    assert slept == [1]


@pytest.mark.asyncio
async def test_a_call_site_can_raise_its_own_timeout(_groq_env):
    """ADR 111: gerar código com saída estruturada tem mediana de 46s; o
    tecto comum de 30s matava cinco em seis chamadas, e o agente repetia a
    ferramenta — o que parecia teimosia do modelo."""
    client = MagicMock()
    client.chat.completions.create = AsyncMock(return_value=_fake_response('{"value": 1}'))

    with patch.object(llm, "get_client", return_value=(client, "m")):
        await llm.complete("p", response_model=_FakeAnswer, prompt_version="v1", timeout=90.0)

    assert client.chat.completions.create.await_args.kwargs["timeout"] == 90.0


@pytest.mark.asyncio
async def test_without_an_explicit_timeout_the_shared_ceiling_applies(_groq_env):
    client = MagicMock()
    client.chat.completions.create = AsyncMock(return_value=_fake_response('{"value": 1}'))

    with patch.object(llm, "get_client", return_value=(client, "m")):
        await llm.complete("p", response_model=_FakeAnswer, prompt_version="v1")

    assert (
        client.chat.completions.create.await_args.kwargs["timeout"] == llm.REQUEST_TIMEOUT_SECONDS
    )


@pytest.mark.asyncio
async def test_cached_tokens_are_reported_when_the_provider_sends_them(_groq_env):
    """A ingestão só é pagável se a cache de prompt funcionar (ADR 52), e sem
    este campo medir isso seria inferir do custo total."""
    fake_client = MagicMock()
    fake_client.chat.completions.create = AsyncMock(
        return_value=_fake_response('{"value": 42}', cached=8)
    )
    with patch("src.tools.llm.openai.AsyncOpenAI", return_value=fake_client):
        result = await llm.complete("q", response_model=_FakeAnswer, prompt_version="v1")

    assert result.token_usage["cached_tokens"] == 8


@pytest.mark.asyncio
async def test_reasoning_effort_is_not_sent_to_a_provider_without_reasoning(monkeypatch, _groq_env):
    """O Llama do Groq rejeita o parâmetro. Como ele passou a estar LIGADO por
    omissão (ADR 128), trocar de provider — que é suposto ser só uma variável
    de ambiente — não pode partir o ciclo de tool-calling."""
    from src.tools import llm_agent

    fake_client = MagicMock()
    fake_client.chat.completions.create = AsyncMock(return_value=_fake_tool_response())
    monkeypatch.setattr(llm_agent, "REASONING_EFFORT", "minimal")
    with patch("src.tools.llm.openai.AsyncOpenAI", return_value=fake_client):
        await llm_agent.agent_step(
            [{"role": "user", "content": "q"}], tools=[], prompt_version="v1"
        )

    assert "reasoning_effort" not in fake_client.chat.completions.create.call_args.kwargs


@pytest.mark.asyncio
async def test_reasoning_effort_reaches_a_reasoning_provider(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "azure_foundry")
    monkeypatch.setenv("AZURE_FOUNDRY_ENDPOINT", "https://foundry.example/openai/v1")
    monkeypatch.setenv("AZURE_FOUNDRY_API_KEY", "k")
    monkeypatch.setenv("AZURE_FOUNDRY_EVAL_DEPLOYMENT", "gpt-5-mini-2025-08-07")
    from src.tools import llm_agent

    fake_client = MagicMock()
    fake_client.chat.completions.create = AsyncMock(return_value=_fake_tool_response())
    monkeypatch.setattr(llm_agent, "REASONING_EFFORT", "minimal")
    with patch("src.tools.llm.openai.AsyncOpenAI", return_value=fake_client):
        await llm_agent.agent_step(
            [{"role": "user", "content": "q"}], tools=[], prompt_version="v1"
        )

    assert fake_client.chat.completions.create.call_args.kwargs["reasoning_effort"] == "minimal"


@pytest.mark.asyncio
async def test_an_empty_effort_restores_the_model_default(monkeypatch):
    """Saída de emergência sem mexer em código: TOOL_CHOICE_REASONING_EFFORT=""."""
    monkeypatch.setenv("LLM_PROVIDER", "azure_foundry")
    monkeypatch.setenv("AZURE_FOUNDRY_ENDPOINT", "https://foundry.example/openai/v1")
    monkeypatch.setenv("AZURE_FOUNDRY_API_KEY", "k")
    monkeypatch.setenv("AZURE_FOUNDRY_EVAL_DEPLOYMENT", "gpt-5-mini-2025-08-07")
    from src.tools import llm_agent

    fake_client = MagicMock()
    fake_client.chat.completions.create = AsyncMock(return_value=_fake_tool_response())
    monkeypatch.setattr(llm_agent, "REASONING_EFFORT", "")
    with patch("src.tools.llm.openai.AsyncOpenAI", return_value=fake_client):
        await llm_agent.agent_step(
            [{"role": "user", "content": "q"}], tools=[], prompt_version="v1"
        )

    assert "reasoning_effort" not in fake_client.chat.completions.create.call_args.kwargs


def test_the_backoff_honours_the_server_retry_after():
    """Num 429 o servidor diz QUANTO esperar. Adivinhar 1s contra uma quota
    por minuto é bater na mesma parede com passos extra (ADR 130)."""
    exc = MagicMock()
    exc.response.headers = {"retry-after": "30"}

    assert llm._backoff_seconds(exc, attempt=1) == 30.0


def test_the_backoff_falls_back_to_exponential_without_the_header():
    exc = MagicMock()
    exc.response.headers = {}

    assert llm._backoff_seconds(exc, attempt=1) == 1.0
    assert llm._backoff_seconds(exc, attempt=2) == 2.0


def test_an_absurd_retry_after_cannot_hang_a_turn():
    exc = MagicMock()
    exc.response.headers = {"retry-after": "86400"}

    assert llm._backoff_seconds(exc, attempt=1) == llm.MAX_BACKOFF_SECONDS

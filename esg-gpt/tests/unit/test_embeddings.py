"""The embeddings client's retry policy (ADR 104).

Same defect as src/tools/llm.py and the same fix: the SDK's own retries
ran under ours instead of replacing them. Kept as its own file because
this client is built separately — there is no provider switch here, the
model is pinned from Fase 1 to the end (proposta §5.17).
"""

from unittest.mock import MagicMock, patch

import openai
import pytest

from src.tools import embeddings


@pytest.fixture(autouse=True)
def _reset_client_cache(monkeypatch):
    monkeypatch.setenv("AZURE_FOUNDRY_ENDPOINT", "https://example.invalid/openai/v1")
    monkeypatch.setenv("AZURE_FOUNDRY_API_KEY", "test-key")
    monkeypatch.setenv("AZURE_FOUNDRY_EMBEDDING_DEPLOYMENT", "text-embedding-3-small")
    embeddings._client = None
    yield
    embeddings._client = None


def test_the_client_disables_the_sdk_own_retries():
    assert embeddings.get_client().max_retries == 0


@pytest.mark.asyncio
async def test_a_transient_failure_backs_off_before_retrying():
    client = MagicMock()
    response = MagicMock()
    response.data = [MagicMock(embedding=[0.1, 0.2])]
    client.embeddings.create = MagicMock(
        side_effect=[openai.APITimeoutError(request=MagicMock()), response]
    )

    async def _create(**kwargs):
        result = client.embeddings.create(**kwargs)
        if isinstance(result, Exception):
            raise result
        return result

    slept: list[float] = []

    async def _sleep(seconds):
        slept.append(seconds)

    fake = MagicMock()
    fake.embeddings.create = _create
    with (
        patch.object(embeddings, "get_client", return_value=fake),
        patch.object(embeddings.asyncio, "sleep", _sleep),
    ):
        vectors = await embeddings.embed(["texto"])

    assert vectors == [[0.1, 0.2]]
    assert slept == [1]


@pytest.mark.asyncio
async def test_a_question_waits_less_than_an_ingestion_batch():
    """ADR 424: um pedido pendurado de uma frase custou 27 s a um lookup."""
    vistos: list[float] = []
    response = MagicMock()
    response.data = [MagicMock(embedding=[0.1])]

    async def _create(**kwargs):
        vistos.append(kwargs["timeout"])
        return response

    fake = MagicMock()
    fake.embeddings.create = _create
    with patch.object(embeddings, "get_client", return_value=fake):
        await embeddings.embed(["uma frase"])
        await embeddings.embed(["x"] * 64)
    assert vistos == [embeddings.QUERY_TIMEOUT_SECONDS, embeddings.REQUEST_TIMEOUT_SECONDS]


@pytest.mark.asyncio
async def test_every_failed_attempt_is_logged(caplog):
    response = MagicMock()
    response.data = [MagicMock(embedding=[0.1])]
    falhas = [openai.APITimeoutError(request=MagicMock())]

    async def _create(**kwargs):
        if falhas:
            raise falhas.pop()
        return response

    async def _sleep(_seconds):
        return None

    fake = MagicMock()
    fake.embeddings.create = _create
    with (
        patch.object(embeddings, "get_client", return_value=fake),
        patch.object(embeddings.asyncio, "sleep", _sleep),
        caplog.at_level("WARNING"),
    ):
        await embeddings.embed(["texto"])
    assert [r.message for r in caplog.records] == ["embeddings_retry"]

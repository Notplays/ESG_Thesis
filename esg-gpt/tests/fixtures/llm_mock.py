"""Mocked LLM fixture for unit tests (src/agents/CLAUDE.md — Testing).

Agents must be unit-testable without a real LLM call: inject this fixture
in place of src/tools/llm.py's client and assert on Pydantic fields / state
transitions, never on LLM prose via string matching.

Patches src.tools.llm.complete at its source, not per-agent-module — every
agent calls it as `llm.complete(...)` via `from src.tools import llm`
(module-qualified access), so this one patch target covers every agent
regardless of which module calls it.
"""

from unittest.mock import AsyncMock, patch

import pytest
from pydantic import BaseModel

from src.tools.llm import LLMCompletion


@pytest.fixture
def mock_llm():
    with patch("src.tools.llm.complete", new_callable=AsyncMock) as mock:

        def set_response(
            parsed: BaseModel,
            *,
            model_version: str = "mock-model",
            token_usage: dict[str, int] | None = None,
        ) -> None:
            mock.return_value = LLMCompletion(
                parsed=parsed,
                model_version=model_version,
                token_usage=token_usage
                or {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            )

        mock.set_response = set_response
        yield mock

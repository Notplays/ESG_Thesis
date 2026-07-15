"""Mocked LLM fixture for unit tests (src/agents/CLAUDE.md — Testing).

Agents must be unit-testable without a real LLM call: inject this fixture
in place of src/tools/llm.py's client and assert on Pydantic fields / state
transitions, never on LLM prose via string matching.
"""

import pytest


@pytest.fixture
def mock_llm():
    raise NotImplementedError("Fase 2: fixture de LLM mockado")

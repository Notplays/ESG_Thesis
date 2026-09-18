"""Cassette-style replay for real LLM calls.

Unlike tests/fixtures/llm_mock.py's hand-built mock, this calls the REAL
src.tools.llm.complete the first time a given (prompt_version, prompt) pair
is seen, records the response to disk, and replays it on every later run —
never a hand-invented response. Keyed by prompt_version, so shipping a new
prompt version is automatically a cache miss.

Two entry points share this cache for src.tools.llm.complete (JSON-mode
structured calls):
- `llm_cassette` — pytest fixture.
- `cassette_context()` — plain async context manager for ad-hoc scripts run
  outside pytest.

A third entry point, `llm_agent_cassette`/`agent_cassette_context()`, covers
the tool-calling agent's own calls (src/tools/llm_agent.agent_step). It needs
a different cache key: a flat (prompt_version, prompt) pair doesn't fit a
multi-turn tool-calling loop with a growing message history, so it's keyed
by `prompt_version + messages + a fingerprint of the tools list` instead —
changing a tool's schema busts the cache the same way editing a prompt's
.md file does for the flat-prompt cassettes above.

Delete the relevant file(s) under tests/fixtures/cassettes/ to force a
fresh live recording.
"""

import hashlib
import json
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from src.tools import llm as llm_module
from src.tools import llm_agent as llm_agent_module

CASSETTES_DIR = Path(__file__).resolve().parent / "cassettes"


def _cassette_path(prompt_version: str, prompt: str) -> Path:
    key = hashlib.sha256(f"{prompt_version}::{prompt}".encode()).hexdigest()[:16]
    safe_version = prompt_version.replace(":", "_").replace("/", "_")
    return CASSETTES_DIR / f"{safe_version}__{key}.json"


@asynccontextmanager
async def cassette_context():
    real_complete = llm_module.complete

    # `timeout` é aceite e reencaminhado, mas NÃO entra na chave da cassette
    # (ADR 111): é uma propriedade do transporte, não do pedido. Incluí-lo
    # invalidaria todas as gravações existentes sem nada mudar na resposta.
    async def replay_or_record(prompt, *, response_model, prompt_version, timeout=None):
        path = _cassette_path(prompt_version, prompt)
        if path.exists():
            data = json.loads(path.read_text())
            return llm_module.LLMCompletion(
                parsed=response_model(**data["parsed"]),
                model_version=data["model_version"],
                token_usage=data["token_usage"],
            )

        result = await real_complete(
            prompt,
            response_model=response_model,
            prompt_version=prompt_version,
            timeout=timeout,
        )

        CASSETTES_DIR.mkdir(exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "prompt_version": prompt_version,
                    "prompt": prompt,
                    "parsed": result.parsed.model_dump(mode="json"),
                    "model_version": result.model_version,
                    "token_usage": result.token_usage,
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n"
        )
        return result

    with patch("src.tools.llm.complete", AsyncMock(side_effect=replay_or_record)):
        yield


@pytest.fixture
async def llm_cassette():
    async with cassette_context():
        yield


def _tools_fingerprint(tools: list[dict]) -> str:
    return hashlib.sha256(json.dumps(tools, sort_keys=True).encode()).hexdigest()[:16]


def _agent_cassette_path(prompt_version: str, messages: list[dict], tools: list[dict]) -> Path:
    key_material = (
        f"{prompt_version}::{json.dumps(messages, sort_keys=True)}::{_tools_fingerprint(tools)}"
    )
    key = hashlib.sha256(key_material.encode()).hexdigest()[:16]
    safe_version = prompt_version.replace(":", "_").replace("/", "_")
    return CASSETTES_DIR / f"agent__{safe_version}__{key}.json"


@asynccontextmanager
async def agent_cassette_context():
    real_agent_step = llm_agent_module.agent_step

    async def replay_or_record(messages, *, tools, prompt_version):
        path = _agent_cassette_path(prompt_version, messages, tools)
        if path.exists():
            data = json.loads(path.read_text())
            tool_call = (
                llm_agent_module.ToolCallRequest(**data["tool_call"])
                if data["tool_call"] is not None
                else None
            )
            return llm_agent_module.AgentTurn(
                tool_call=tool_call,
                model_version=data["model_version"],
                token_usage=data["token_usage"],
            )

        result = await real_agent_step(messages, tools=tools, prompt_version=prompt_version)

        CASSETTES_DIR.mkdir(exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "prompt_version": prompt_version,
                    "messages": messages,
                    "tools_fingerprint": _tools_fingerprint(tools),
                    "tool_call": (
                        result.tool_call._asdict() if result.tool_call is not None else None
                    ),
                    "model_version": result.model_version,
                    "token_usage": result.token_usage,
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n"
        )
        return result

    with patch("src.tools.llm_agent.agent_step", AsyncMock(side_effect=replay_or_record)):
        yield


@pytest.fixture
async def llm_agent_cassette():
    async with agent_cassette_context():
        yield

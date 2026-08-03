"""Cassette-style replay for real LLM calls (ADR 25).

Not the same thing as tests/fixtures/llm_mock.py's hand-built mock: this
calls the REAL src.tools.llm.complete the first time a given
(prompt_version, prompt) pair is seen, records the response to disk, and
replays it on every later run — never a hand-invented response, which
would defeat the point of testing against real infrastructure
(tests/integration/test_graph.py's own docstring). Keyed by prompt_version,
so shipping a new prompt version (a new .md file + registry entry,
scripts/seed_prompts.py) is automatically a cache miss — a cassette can
never silently keep testing a retired prompt version.

Why this exists: repeatedly re-running the full integration suite while
debugging something UNRELATED to the LLM (Qdrant, Redis, an indicator
code), plus repeated ad-hoc manual validation scripts, burned through
Groq's free-tier daily token quota in a single day (docs/decisions.md,
ADR 25) — the routing/wiring being exercised doesn't need a fresh live
call every time, only the FIRST time (or after a prompt change).

Two entry points, same underlying cache, for src.tools.llm.complete
(JSON-mode structured calls — contextualizer.py and the LLM-nested tools in
src/agents/tools_registry.py, e.g. run_analysis's code generation, still
use this):
- `llm_cassette` — pytest fixture.
- `cassette_context()` — plain async context manager, for ad-hoc manual
  validation scripts run directly with `python3` (not under pytest) —
  import and use exactly like any other async with block.

A THIRD entry point, `llm_agent_cassette`/`agent_cassette_context()`, covers
the LLM-first tool-calling agent's own calls (src/tools/llm_agent.agent_step,
src/agents/orchestrator.py) — a DIFFERENT cache key is required there: a
flat (prompt_version, prompt) pair doesn't fit a multi-turn tool-calling
loop, where the same prompt_version is called repeatedly with a GROWING
message history and a fixed but versionable tool schema list. Keyed by
`prompt_version + messages + a fingerprint of the tools list` instead —
changing a tool's schema (a new argument, a reworded description) is
exactly as much a cache-busting change as editing a prompt's .md file
already is for the flat-prompt cassettes above; same "never edit in place,
only add" discipline applies to src/agents/tools_registry.py's TOOL_SCHEMAS
as already applies to src/agents/prompts/*.md.

Delete the relevant file(s) under tests/fixtures/cassettes/ to force a
fresh live recording (e.g. after hand-verifying a prompt/tool-schema change
actually still behaves correctly against the real model).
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

    async def replay_or_record(prompt, *, response_model, prompt_version):
        path = _cassette_path(prompt_version, prompt)
        if path.exists():
            data = json.loads(path.read_text())
            return llm_module.LLMCompletion(
                parsed=response_model(**data["parsed"]),
                model_version=data["model_version"],
                token_usage=data["token_usage"],
            )

        result = await real_complete(
            prompt, response_model=response_model, prompt_version=prompt_version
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

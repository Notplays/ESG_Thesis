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

Two entry points, same underlying cache:
- `llm_cassette` — pytest fixture, for tests/integration/test_graph.py.
- `cassette_context()` — plain async context manager, for ad-hoc manual
  validation scripts run directly with `python3` (not under pytest) —
  import and use exactly like any other async with block.

Delete the relevant file(s) under tests/fixtures/cassettes/ to force a
fresh live recording (e.g. after hand-verifying a prompt change actually
still behaves correctly against the real model).
"""

import hashlib
import json
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from src.tools import llm as llm_module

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

"""Mocked tool-calling LLM fixture for unit tests of the new LLM-first agent
(src/agents/orchestrator.py, src/agents/tools_registry.py).

Patches src.tools.llm_agent.agent_step at its source, not per-caller — same
"patch the module attribute, not a bound name" discipline as
tests/fixtures/llm_mock.py: src.agents.orchestrator calls it as
`llm_agent.agent_step(...)` (module-qualified), so this one patch target
covers it regardless of how many call sites exist.

Unlike llm_mock.py's `set_response` (the agent under test makes exactly ONE
LLM call), the tool-calling cycle calls `agent_step` once per loop
iteration — so this fixture queues a SEQUENCE of `AgentTurn`s via
`queue_tool_call`/`queue_final_answer`/`queue_clarify`, consumed one per
call, in order. Queue every turn a test needs BEFORE invoking the graph —
`mock.side_effect` is (re)assigned from the queued list on every `queue_*`
call, and assigning an iterable to `side_effect` converts it to an iterator
immediately, so turns queued AFTER the mock has already been called once
would never be seen.
"""

import itertools
from unittest.mock import AsyncMock, patch

import pytest

from src.tools.llm_agent import AgentTurn, ToolCallRequest

_DEFAULT_TOKEN_USAGE = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}


@pytest.fixture
def mock_agent_llm():
    with patch("src.tools.llm_agent.agent_step", new_callable=AsyncMock) as mock:
        turns: list[AgentTurn] = []
        call_ids = itertools.count(1)

        def _queue(
            tool_call: ToolCallRequest | None, *, model_version: str, token_usage: dict
        ) -> None:
            turns.append(
                AgentTurn(
                    tool_call=tool_call, model_version=model_version, token_usage=token_usage
                )
            )
            mock.side_effect = list(turns)

        def queue_tool_call(
            name: str,
            arguments: dict,
            *,
            call_id: str | None = None,
            model_version: str = "mock-model",
            token_usage: dict | None = None,
        ) -> str:
            """Enfileira uma tool_call qualquer (fetch_*/resolve_*/run_analysis/
            ask_user_to_clarify/submit_final_answer — todas passam por aqui, o
            orchestrator não distingue no ponto em que lê o AgentTurn). Devolve
            o call_id usado, para o teste poder referenciá-lo mais tarde (ex.
            source_tool_call_id de um run_analysis)."""
            resolved_id = call_id or f"call_{next(call_ids)}"
            _queue(
                ToolCallRequest(id=resolved_id, name=name, arguments=arguments),
                model_version=model_version,
                token_usage=token_usage or dict(_DEFAULT_TOKEN_USAGE),
            )
            return resolved_id

        def queue_final_answer(
            answer_text: str, *, cited_values: list[dict] | None = None, call_id: str | None = None
        ) -> str:
            return queue_tool_call(
                "submit_final_answer",
                {"answer_text": answer_text, "cited_values": cited_values or []},
                call_id=call_id,
            )

        def queue_clarify(
            clarification_type: str, options: list[dict], *, call_id: str | None = None
        ) -> str:
            return queue_tool_call(
                "ask_user_to_clarify",
                {"clarification_type": clarification_type, "options": options},
                call_id=call_id,
            )

        def queue_no_tool_call(
            *, model_version: str = "mock-model", token_usage: dict | None = None
        ) -> None:
            """Caso-limite nunca observado ao vivo com tool_choice="required"
            (ver src/tools/llm_agent.py) mas sem garantia estrutural — testa a
            degradação em agent_step quando turn.tool_call é None."""
            resolved_usage = token_usage or dict(_DEFAULT_TOKEN_USAGE)
            _queue(None, model_version=model_version, token_usage=resolved_usage)

        mock.queue_tool_call = queue_tool_call
        mock.queue_final_answer = queue_final_answer
        mock.queue_clarify = queue_clarify
        mock.queue_no_tool_call = queue_no_tool_call
        yield mock

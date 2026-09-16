"""Integration tests for the tool-calling cycle (src/agents/orchestrator.py
+ src/agents/graph.py) — the 4 core scenarios exercised end to end.

Real Postgres/Redis/Qdrant/World Bank API, same policy as the rest of this
project's integration tests (tests/integration/test_checkpointer.py) —
mocking the pieces that catch real bugs would defeat the point. Only the
tool-calling LLM turns themselves (src/tools/llm_agent.agent_step) go
through `llm_agent_cassette` (tests/fixtures/llm_cassette.py): recorded once
against the real model, replayed after, keyed by prompt_version + messages +
a fingerprint of the tool schema list — a schema change invalidates the
cassette the same way a prompt edit already does. Marked
`@pytest.mark.live_llm`: `pytest -m "not live_llm"` skips these three;
deleting the matching file(s) under tests/fixtures/cassettes/ forces a fresh
live recording.

The 4th scenario (verification correcting a forced divergence) does NOT go
through the LLM at all, mocked or cassette — the only honest way to test
"a forced divergence gets corrected" is to force one, which requires
citing a value the model did not actually choose to cite. It calls the
real fetch_indicator_data tool body (real World Bank API/cache) directly,
then feeds a deliberately wrong citation into the real verifier.
"""

import uuid

import pytest
from langgraph.types import Command

from src.agents import tools_registry, verifier
from src.agents.graph import RECURSION_LIMIT, build_graph
from src.models.state import ESGQueryState
from src.tools.checkpointer import get_checkpointer


def _base_state(question: str, thread_id: str) -> ESGQueryState:
    return {
        "raw_message": question,
        "thread_id": thread_id,
        "trace_id": thread_id,
        "user_sub": "integration-test",
        "locale": None,
        "history_window": None,
        "rewritten": None,
        "messages": [],
        "iteration_count": 0,
        "pending_tool_call": None,
        "tool_call_results": {},
        "tool_call_signatures": {},
        "resolved_indicator_codes": [],
        "final_answer": None,
        "cited_values": None,
        "verification": None,
        "answer_lineage": None,
        "fallback_level": "none",
        "prompt_versions": {},
        "token_usage": {},
        "status": "pending",
    }


def _config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": RECURSION_LIMIT}


def _tool_calls_made(result: dict) -> list[str]:
    return [
        tool_call["function"]["name"]
        for message in result["messages"]
        if message.get("role") == "assistant"
        for tool_call in (message.get("tool_calls") or [])
    ]


@pytest.mark.integration
@pytest.mark.live_llm
@pytest.mark.asyncio
async def test_simple_question_fetches_data_and_submits_answer(llm_agent_cassette):
    """Simple question, no ambiguity expected: no indicator involved,
    deliberately avoiding the real ambiguity risk of the dense indicator
    catalog (live-confirmed that even "population" has candidates close
    enough to trigger ask_user_to_clarify — see the ambiguity scenario
    below) — fetch_region_membership -> submit_final_answer, no
    interrupt()."""
    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)
    thread_id = f"test-cycle-simple-{uuid.uuid4()}"

    try:
        question = "What countries are in the European Union?"
        result = await graph.ainvoke(_base_state(question, thread_id), config=_config(thread_id))

        assert "__interrupt__" not in result
        assert result["final_answer"] is not None
        assert result["status"] in ("verified", "completed", "delivered_low_confidence")

        tool_names = _tool_calls_made(result)
        assert "fetch_region_membership" in tool_names
        assert tool_names[-1] == "submit_final_answer"
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.live_llm
@pytest.mark.asyncio
async def test_ambiguous_question_clarifies_then_resolves(llm_agent_cassette):
    """Question with genuine indicator ambiguity (CO2 per capita — the
    catalog has several close GHG/PPP variants): ask_user_to_clarify ->
    resume -> submit_final_answer."""
    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)
    thread_id = f"test-cycle-ambiguous-{uuid.uuid4()}"
    config = _config(thread_id)

    try:
        question = "What was Portugal's CO2 emissions per capita in 2021?"
        paused = await graph.ainvoke(_base_state(question, thread_id), config=config)

        assert "__interrupt__" in paused
        payload = paused["__interrupt__"][0].value
        assert payload["type"] == "indicator_ambiguous"
        options = [opt["value"] for opt in payload["options"] if opt["value"] != "none_of_these"]
        assert len(options) >= 2  # genuine ambiguity, not a single candidate

        result = await graph.ainvoke(Command(resume=options[0]), config=config)

        assert result["final_answer"] is not None
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.live_llm
@pytest.mark.asyncio
async def test_off_topic_question_submits_directly_without_tools(llm_agent_cassette):
    """Sem ferramenta nenhuma que sirva: submit_final_answer direto, sem
    fetch/resolve nenhum pelo caminho, cited_values vazio."""
    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)
    thread_id = f"test-cycle-offtopic-{uuid.uuid4()}"

    try:
        question = "Give me a recipe for lasagna."
        result = await graph.ainvoke(_base_state(question, thread_id), config=_config(thread_id))

        assert _tool_calls_made(result) == ["submit_final_answer"]
        assert result["cited_values"] == []
        assert result["final_answer"] is not None
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.live_llm
@pytest.mark.asyncio
async def test_verification_enabled_corrects_forced_divergence(monkeypatch, llm_cassette):
    """A correção automática só é defensável quando a fonte tem um valor
    PRIMÁRIO inequívoco (src/agents/verifier.py:_primary_value) — um
    fetch_indicator_data real devolve a série multi-ano inteira, nunca um
    valor só (por isso não serve aqui); run_analysis.output É esse caso,
    por isso esta é a ferramenta real usada para forçar a divergência.
    EN.GHG.CO2.PC.CE.AR5 (não SP.POP.TOTL): confirmado ao vivo que a API
    real do World Bank devolve 502 de forma reproduzível para SP.POP.TOTL
    combinado com per_page=1000 (src/tools/worldbank.py) neste momento —
    instabilidade do lado deles, nada a ver com este teste."""
    monkeypatch.setenv("VERIFY_NUMBERS_ENABLED", "true")
    verifier._verify_enabled = None

    tool_state = {
        "trace_id": "trace-1",
        "resolved_indicator_codes": ["EN.GHG.CO2.PC.CE.AR5"],
        "tool_call_results": {},
        "prompt_versions": {},
        "token_usage": {},
    }
    fetch_result = await tools_registry.fetch_indicator_data(
        {"indicator_code": "EN.GHG.CO2.PC.CE.AR5", "country_codes": ["PRT"], "year": 2021},
        tool_state,
    )
    assert "error" not in fetch_result.content
    tool_state["tool_call_results"]["call_fetch"] = fetch_result.content

    analysis_result = await tools_registry.run_analysis(
        {
            "question": "What was the value in 2021?",
            "source_tool_call_id": "call_fetch",
        },
        tool_state,
    )
    assert analysis_result.content["error"] is None
    real_value = analysis_result.content["output"]
    assert isinstance(real_value, (int, float))

    verify_state = {
        "trace_id": "trace-1",
        "final_answer": f"Portugal's CO2 emissions per capita in 2021 were {real_value + 999}.",
        "cited_values": [{"value": real_value + 999, "source_tool_call_id": "call_analysis"}],
        "tool_call_results": {"call_analysis": analysis_result.content},
    }

    result = await verifier.run(verify_state)

    report = result["verification"]
    # Since ADR 103 this citation names a run_analysis result, and a computed
    # value is addressed by its own call — so it takes the CONSTRUCTION path
    # instead of being corrected after the fact. The guarantee under test is
    # unchanged, and in fact stronger: the forced +999 is not repaired once
    # written, it never reaches the answer at all. What changed is which
    # counters record it.
    assert report.reference_resolved_count == 1
    assert report.reference_mismatch_count == 1
    assert report.corrected_count == 0
    assert result["cited_values"][0]["value"] == real_value
    assert result["cited_values"][0]["verified"] is True

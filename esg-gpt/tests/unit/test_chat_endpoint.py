"""The state contract of the HTTP entry point (ADR 67).

The two failure modes here are silent, which is why they are tested
directly rather than through an end-to-end call: resending the
conversation keys wipes the memory the checkpoint holds, and NOT resetting
the per-turn keys makes a second question continue the first one's
tool-calling loop.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from src.api import chat
from src.models.db import User


def _request(**overrides):
    payload = {"thread_id": "t1", "message": "qual a poluição do Brasil?"}
    payload.update(overrides)
    return chat.ChatRequest(**payload)


def test_a_new_turn_never_resends_the_conversation_keys():
    """These carry the conversation on the checkpoint. Sending them — which
    every hand-written test harness does out of habit — would reopen the
    anti-hallucination gate and leave explain_previous_answer with nothing
    to explain."""
    turn = chat._new_turn_state(_request(), user_sub="u1", trace_id="tr1")

    assert not set(turn) & set(chat._CONVERSATION_KEYS)


def test_a_new_turn_resets_every_per_turn_key():
    """agent_step seeds its system message only `if not state["messages"]`,
    so a leftover message list would continue the previous question's loop
    (invariant #5)."""
    turn = chat._new_turn_state(_request(), user_sub="u1", trace_id="tr1")

    assert turn["messages"] == []
    assert turn["iteration_count"] == 0
    assert turn["rewritten"] is None
    assert turn["final_answer"] is None
    assert turn["status"] == "pending"
    assert turn["coverage_retry_done"] is False
    assert turn["unmatched_mentions"] == []


def test_the_first_turn_of_a_thread_initializes_the_conversation_keys():
    """Nothing to inherit yet — a partial state would KeyError in the
    first node that reads one of them."""
    fresh = chat._fresh_conversation_state()

    assert set(fresh) == set(chat._CONVERSATION_KEYS)
    assert fresh["tool_call_results"] == {}
    assert fresh["resolved_indicator_codes"] == []


def _client(graph_result, *, has_history=False):
    app_user = User(user_id="u1", role="user", api_key_hash="x")
    checkpointer = MagicMock()
    checkpointer.aget_tuple = AsyncMock(return_value=object() if has_history else None)
    graph = MagicMock()
    graph.ainvoke = AsyncMock(return_value=graph_result)

    from src.api.main import app

    app.dependency_overrides[chat.get_current_user] = lambda: app_user
    return (
        TestClient(app),
        graph,
        patch.object(chat, "get_checkpointer", AsyncMock(return_value=checkpointer)),
        patch.object(chat, "build_graph", return_value=graph),
    )


def test_an_answer_comes_back_with_its_status_and_lineage():
    result = {
        "status": "verified",
        "final_answer": "14.9 µg/m³",
        "fallback_level": "partial",
        "answer_lineage": [],
    }
    client, graph, cp_patch, graph_patch = _client(result)
    with cp_patch, graph_patch:
        response = client.post("/v1/chat", json={"thread_id": "t1", "message": "poluição?"})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "verified"
    assert body["answer"] == "14.9 µg/m³"
    assert body["fallback_level"] == "partial"


def test_an_interrupt_comes_back_as_a_clarification_not_an_answer():
    interrupt = MagicMock()
    interrupt.value = {"type": "indicator_ambiguous", "options": []}
    client, graph, cp_patch, graph_patch = _client(
        {"__interrupt__": [interrupt], "status": "pending"}
    )
    with cp_patch, graph_patch:
        response = client.post("/v1/chat", json={"thread_id": "t1", "message": "poluição?"})

    body = response.json()
    assert body["status"] == "awaiting_clarification"
    assert body["clarification"]["type"] == "indicator_ambiguous"
    assert body["answer"] is None


def test_a_resume_drives_the_graph_with_a_command_not_a_new_state():
    client, graph, cp_patch, graph_patch = _client(
        {"status": "verified", "final_answer": "ok", "answer_lineage": []}, has_history=True
    )
    with cp_patch, graph_patch:
        client.post("/v1/chat", json={"thread_id": "t1", "resume": "EN.ATM.PM25.MC.M3"})

    payload = graph.ainvoke.await_args[0][0]
    assert payload.resume == "EN.ATM.PM25.MC.M3"


@pytest.mark.parametrize(
    "body",
    [
        {"thread_id": "t1"},
        {"thread_id": "t1", "message": "olá", "resume": "X"},
    ],
)
def test_a_request_must_carry_exactly_one_of_message_or_resume(body):
    """Neither means nothing to do; both means a thread starting a question
    and answering a pending one at once."""
    client, _, cp_patch, graph_patch = _client({})
    with cp_patch, graph_patch:
        response = client.post("/v1/chat", json=body)

    assert response.status_code == 422

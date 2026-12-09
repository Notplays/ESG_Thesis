"""The state contract of the HTTP entry point (ADR 67).

The two failure modes here are silent, which is why they are tested
directly rather than through an end-to-end call: resending the
conversation keys wipes the memory the checkpoint holds, and NOT resetting
the per-turn keys makes a second question continue the first one's
tool-calling loop.
"""

import asyncio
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


def test_a_new_turn_and_a_resume_both_start_the_latency_clock():
    # ADR 414: a resumed clarification counts from the resume, not from the
    # first request, so the person's reading time is never latency.
    turn = chat._new_turn_state(_request(), user_sub="u1", trace_id="tr1")
    assert isinstance(turn["request_started_at"], float)

    body = chat.ChatRequest(resume="EN.ATM.CO2E.PC", thread_id="t1")
    comando = asyncio.run(chat._payload_for(body, None, {}, user_sub="u1", trace_id="tr1"))
    assert isinstance(comando.update["request_started_at"], float)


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


def _client(graph_result, *, has_history=False, pending_question=True):
    app_user = User(user_id="u1", role="user", api_key_hash="x")
    checkpointer = MagicMock()
    checkpointer.aget_tuple = AsyncMock(return_value=object() if has_history else None)
    graph = MagicMock()
    graph.ainvoke = AsyncMock(return_value=graph_result)
    graph.aget_state = AsyncMock(
        return_value=MagicMock(interrupts=(MagicMock(),) if pending_question else ())
    )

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


def test_the_checkpoint_belongs_to_the_key_that_sent_the_thread():
    """ADR 393: another key sending the same thread_id must not continue it."""
    client, graph, cp_patch, graph_patch = _client(
        {"status": "verified", "final_answer": "ok", "answer_lineage": []}
    )
    with cp_patch, graph_patch:
        client.post("/v1/chat", json={"thread_id": "t1", "message": "poluição?"})

    config = graph.ainvoke.await_args.kwargs["config"]
    assert config["configurable"]["thread_id"] == "u1:t1"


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


def test_a_resume_with_no_pending_question_never_reaches_the_graph():
    """A second click on a clarification option re-ran the last turn and
    charged the visitor again."""
    client, graph, cp_patch, graph_patch = _client(
        {"status": "verified", "final_answer": "ok", "answer_lineage": []},
        has_history=True,
        pending_question=False,
    )
    with cp_patch, graph_patch:
        response = client.post("/v1/chat", json={"thread_id": "t1", "resume": "EN.ATM.PM25.MC.M3"})

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "no_pending_clarification"
    graph.ainvoke.assert_not_awaited()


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


def _streaming_client(updates, *, has_history=False):
    client, graph, cp_patch, graph_patch = _client({}, has_history=has_history)

    async def astream(payload, config=None, stream_mode=None):
        for update in updates:
            yield update

    graph.astream = astream
    return client, cp_patch, graph_patch


def _events(raw: str) -> list[tuple[str, dict]]:
    import json

    out = []
    for block in raw.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        out.append((lines["event"], json.loads(lines["data"])))
    return out


def test_the_stream_emits_one_progress_event_per_node_then_the_answer():
    """Only phases stream; the text arrives whole, after verify released it
    (invariant #7)."""
    client, cp_patch, graph_patch = _streaming_client(
        [
            {"contextualize": {"rewritten": "x"}},
            {"agent_step": {"iteration_count": 1}},
            {"verify": {"verification": {}}},
            {
                "report": {
                    "status": "verified",
                    "final_answer": "14.9 µg/m³",
                    "fallback_level": "none",
                    "answer_lineage": [],
                }
            },
        ]
    )
    with cp_patch, graph_patch:
        response = client.post("/v1/chat/stream", json={"thread_id": "t1", "message": "poluição?"})

    events = _events(response.text)
    assert [name for name, _ in events] == ["progress"] * 4 + ["result"]
    assert [data["phase"] for _, data in events[:4]] == [
        "understanding",
        "thinking",
        "verifying",
        "finalising",
    ]
    assert all("final_answer" not in data and "answer" not in data for _, data in events[:4])
    assert events[-1][1]["answer"] == "14.9 µg/m³"


def test_the_stream_ends_on_a_clarification_instead_of_a_result():
    interrupt = MagicMock()
    interrupt.value = {"type": "indicator_ambiguous", "options": []}
    client, cp_patch, graph_patch = _streaming_client(
        [{"agent_step": {}}, {"__interrupt__": [interrupt]}]
    )
    with cp_patch, graph_patch:
        response = client.post("/v1/chat/stream", json={"thread_id": "t1", "message": "poluição?"})

    events = _events(response.text)
    assert events[-1][0] == "clarification"
    assert events[-1][1]["status"] == "awaiting_clarification"
    assert events[-1][1]["answer"] is None


@pytest.mark.asyncio
async def test_a_cancelled_request_does_not_cancel_the_turn():
    """ADR 67 point 2: a closed tab loses the response, never leaves the
    checkpoint half-written mid tool-loop."""
    import asyncio

    finished = asyncio.Event()

    async def turn():
        await asyncio.sleep(0.05)
        finished.set()
        return {"status": "verified"}

    watcher = asyncio.ensure_future(chat._detached(turn()))
    await asyncio.sleep(0)
    watcher.cancel()
    with pytest.raises(asyncio.CancelledError):
        await watcher

    await asyncio.wait_for(finished.wait(), timeout=1)


def test_a_history_window_reaches_the_graph_as_turns_not_dicts():
    """ADR 113: o estado declara list[Turn] e o Contextualizador faz
    `turn.content`. O endpoint enfiava os dicionários crus do pedido, pelo
    que QUALQUER pedido com histórico real rebentava com AttributeError —
    invisível porque nenhum teste do endpoint enviava histórico."""
    from src.models.contracts import Turn

    body = chat.ChatRequest(
        thread_id="t1",
        message="e por pessoa?",
        history_window=[
            {
                "role": "user",
                "content": "emissoes de CO2 do Brasil em 2022?",
                "timestamp": "2026-09-18T10:00:00Z",
            }
        ],
    )

    turn = chat._new_turn_state(body, user_sub="u1", trace_id="tr1")["history_window"][0]

    assert isinstance(turn, Turn)
    assert turn.content == "emissoes de CO2 do Brasil em 2022?"


def test_a_malformed_history_window_is_refused_at_the_boundary():
    """Melhor 422 no limite do que AttributeError dentro do grafo."""
    with pytest.raises(Exception) as erro:
        chat.ChatRequest(
            thread_id="t1",
            message="e por pessoa?",
            history_window=[{"role": "narrator", "content": "x"}],
        )

    assert "history_window" in str(erro.value)


def test_the_endpoint_uses_the_id_the_middleware_already_bound():
    """ADR 115: o middleware calcula o id, liga-o ao logging e devolve-o no
    cabeçalho. O endpoint recalculava-o — sem cabeçalho do cliente, cada um
    gerava o SEU uuid, e a auditoria deixava de bater certo com os logs."""
    result = {"status": "verified", "final_answer": "x", "answer_lineage": []}
    client, graph, cp_patch, graph_patch = _client(result)

    with cp_patch, graph_patch:
        resposta = client.post("/v1/chat", json={"thread_id": "t1", "message": "olá?"})

    corpo = resposta.json()
    # O middleware ecoa o id no cabeçalho; o corpo tem de trazer o mesmo.
    assert corpo["trace_id"] == resposta.headers["X-Request-ID"]


def test_a_client_supplied_request_id_is_still_honoured():
    result = {"status": "verified", "final_answer": "x", "answer_lineage": []}
    client, graph, cp_patch, graph_patch = _client(result)

    with cp_patch, graph_patch:
        resposta = client.post(
            "/v1/chat",
            json={"thread_id": "t1", "message": "olá?"},
            headers={"X-Request-ID": "6f1c2b9e-1d3a-4c5b-8e7f-0a1b2c3d4e5f"},
        )

    assert resposta.json()["trace_id"] == "6f1c2b9e-1d3a-4c5b-8e7f-0a1b2c3d4e5f"


def test_prose_checked_answer_keeps_the_verified_note_without_lineage():
    """ADR 406: sem verificador não há linhagem; a prosa conferida é o que vale."""
    from src.models.contracts import VerificationReport

    prosa = VerificationReport(
        enabled=False, checked_count=0, verified_count=0, prose_checked=True, prose_number_count=1
    )
    com = {"status": "verified", "answer_lineage": [], "verification": prosa, "locale": "en"}
    sem = {"status": "verified", "answer_lineage": [], "verification": None, "locale": "en"}

    assert "Confirmed" in chat._status_note(com)
    assert "Confirmed" not in chat._status_note(sem)


def test_a_rag_answer_the_judge_confirmed_keeps_the_verified_note():
    """ADR 432: sem números e sem linhagem, o texto que o juiz conferiu é confirmado."""
    from src.models.contracts import GroundingReport

    juiz = GroundingReport(enabled=True, reason="judged")
    resultado = {
        "status": "verified",
        "answer_lineage": [],
        "verification": None,
        "sentence_check": {"ran": True},
        "grounding": juiz,
        "locale": "pt",
    }
    assert "Confirmado" in chat._status_note(resultado)


class _FakeRedis:
    def __init__(self, held: dict | None = None):
        self.data = dict(held or {})

    async def set(self, key, value, nx=False, ex=None):
        if nx and key in self.data:
            return None
        self.data[key] = value
        return True

    async def get(self, key):
        return self.data.get(key)

    async def delete(self, key):
        self.data.pop(key, None)


def test_a_second_turn_on_a_busy_thread_is_refused_before_the_graph():
    """Two resumes landing together broke the thread for good (2026-12-09)."""
    redis = _FakeRedis({"chat:turn:u1:t1": "another-trace"})
    client, graph, cp_patch, graph_patch = _client(
        {"status": "verified", "final_answer": "ok", "answer_lineage": []}, has_history=True
    )
    with cp_patch, graph_patch, patch.object(chat, "get_redis", return_value=redis):
        response = client.post("/v1/chat", json={"thread_id": "t1", "resume": "X"})

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "turn_in_progress"
    graph.ainvoke.assert_not_awaited()
    assert redis.data == {"chat:turn:u1:t1": "another-trace"}


def test_the_thread_is_free_again_once_the_turn_ends():
    redis = _FakeRedis()
    client, graph, cp_patch, graph_patch = _client(
        {"status": "verified", "final_answer": "ok", "answer_lineage": []}
    )
    with cp_patch, graph_patch, patch.object(chat, "get_redis", return_value=redis):
        first = client.post("/v1/chat", json={"thread_id": "t1", "message": "poluição?"})
        second = client.post("/v1/chat", json={"thread_id": "t1", "message": "e em 2010?"})

    assert (first.status_code, second.status_code) == (200, 200)
    assert redis.data == {}


def test_a_refused_resume_frees_the_thread():
    redis = _FakeRedis()
    client, graph, cp_patch, graph_patch = _client({}, has_history=True, pending_question=False)
    with cp_patch, graph_patch, patch.object(chat, "get_redis", return_value=redis):
        response = client.post("/v1/chat", json={"thread_id": "t1", "resume": "X"})

    assert response.status_code == 409
    assert redis.data == {}


def test_a_redis_outage_does_not_block_the_chat():
    broken = MagicMock()
    broken.set = AsyncMock(side_effect=ConnectionError("redis down"))
    broken.get = AsyncMock(side_effect=ConnectionError("redis down"))
    client, graph, cp_patch, graph_patch = _client(
        {"status": "verified", "final_answer": "ok", "answer_lineage": []}
    )
    with cp_patch, graph_patch, patch.object(chat, "get_redis", return_value=broken):
        response = client.post("/v1/chat", json={"thread_id": "t1", "message": "poluição?"})

    assert response.status_code == 200


def test_a_visitor_has_one_turn_at_a_time_across_threads():
    """Parallel turns on different threads each passed the balance check and
    together overshot the credit (security review, 2026-12-09)."""
    visitor_a = {"configurable": {"thread_id": "v-abc:w-1"}}
    visitor_b = {"configurable": {"thread_id": "v-abc:w-2"}}
    role = {"configurable": {"thread_id": "jury:t1"}}

    assert chat._turn_lock_key(visitor_a) == chat._turn_lock_key(visitor_b) == "chat:turn:v-abc"
    assert chat._turn_lock_key(role) == "chat:turn:jury:t1"


def test_a_failed_turn_on_chat_is_still_charged():
    """The stream endpoint charged a failed turn; /v1/chat did not."""
    client, graph, cp_patch, graph_patch = _client({})
    graph.ainvoke = AsyncMock(side_effect=RuntimeError("boom"))
    spend = AsyncMock()
    with (
        cp_patch,
        graph_patch,
        patch.object(chat, "record_spend", spend),
        pytest.raises(RuntimeError),
    ):
        client.post("/v1/chat", json={"thread_id": "t1", "message": "poluição?"})

    spend.assert_awaited_once()

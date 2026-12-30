"""Knowledge Mode when the passages are about another topic, or nobody looked (ADR 471)."""

import json

import pytest

from src.agents import orchestrator, report, tools_registry, verifier
from src.models.contracts import GroundingReport


def _call(call_id: str, name: str) -> dict:
    return {
        "role": "assistant",
        "tool_calls": [{"id": call_id, "function": {"name": name, "arguments": "{}"}}],
    }


def _document_answer(supported: int, claims: int, **extra) -> dict:
    return {
        "trace_id": "t",
        "iteration_count": 2,
        "messages": [
            _call("s1", "search_esg_documents"),
            {"role": "tool", "tool_call_id": "s1", "content": "climate governance passage"},
            _call("f1", "submit_final_answer"),
        ],
        "tool_call_results": {
            "s1": {"query": "q", "excerpt_count": 1, "excerpts": [{"text": "climate governance"}]}
        },
        "retrieved_chunks": [{"chunk_id": "c1", "text": "climate governance"}],
        "final_answer": "The commission changed trust in the courts.",
        "sentence_check": {"ran": True, "claims": claims, "supported_claims": supported},
        "grounding": GroundingReport(enabled=True, reason="judged", sentences=[], chunk_ids=["c1"]),
        **extra,
    }


@pytest.mark.parametrize(
    ("supported", "claims", "withdraw"),
    [(0, 6, True), (6, 22, True), (3, 6, False), (8, 12, False), (0, 0, False)],
)
def test_passages_are_withdrawn_below_half_of_the_claims(supported, claims, withdraw) -> None:
    state = _document_answer(supported, claims)
    assert orchestrator.should_withdraw_the_passages(state) is withdraw


def test_passages_are_withdrawn_once_and_only_after_the_judge() -> None:
    assert not orchestrator.should_withdraw_the_passages(
        _document_answer(0, 6, uncovered_retry_done=True)
    )
    failed = _document_answer(0, 6)
    failed["sentence_check"]["ran"] = False
    assert not orchestrator.should_withdraw_the_passages(failed)
    # Judged against tool results (an indicator explained from the catalogue), not passages.
    assert not orchestrator.should_withdraw_the_passages(_document_answer(0, 6, grounding=None))


def test_the_model_answers_again_without_the_passages() -> None:
    new = orchestrator.uncovered_retry(_document_answer(0, 6))
    assert "climate governance" not in json.dumps(new["messages"])
    assert new["messages"][-1]["tool_call_id"] == "f1"
    assert new["retrieved_chunks"][0]["withheld"] is True
    assert new["sentence_check"] is None and new["grounding"] is None
    assert new["refusals"][-1]


def test_the_new_answer_is_knowledge_mode_even_undeclared() -> None:
    new = orchestrator.uncovered_retry(_document_answer(0, 6))
    new = {**new, "final_answer": "From general knowledge…", "unsupported_parts": []}
    assert report._knowledge_mode(new)


async def test_the_verifier_sends_the_whole_draft_back(monkeypatch) -> None:
    async def same(state):
        return state

    async def judged(state):
        return {**_document_answer(0, 6), "final_answer": ""}

    monkeypatch.setattr(verifier, "_is_verification_enabled", lambda: False)
    monkeypatch.setattr(verifier, "_verify_numbers", same)
    monkeypatch.setattr(verifier, "_check_sentences", judged)
    monkeypatch.setattr(orchestrator, "_should_demand_sources_for_numbers", lambda s: False)
    draft = _document_answer(0, 6)
    out = await verifier.run(draft)
    assert out["recusa_pendente"] == "uncovered_retry"
    assert out["final_answer"] == draft["final_answer"]


async def test_a_second_search_does_not_bring_the_passages_back() -> None:
    r = await tools_registry.search_esg_documents({"query": "x"}, {"uncovered_retry_done": True})
    assert r.content["error"] == report._CORPUS_EXHAUSTED


def _conversation(**result) -> dict:
    return {
        "messages": [_call("g1", "answer_general_question")],
        "tool_call_results": {"g1": {"answer": "It means two things.", **result}},
        "final_answer": "It means two things.",
    }


def test_the_conversational_tool_is_knowledge_mode_only_after_a_fruitless_search() -> None:
    assert report._knowledge_mode(_conversation(no_document_covers=True))
    assert not report._knowledge_mode(_conversation(no_document_covers=False))
    assert not report._knowledge_mode(_conversation())


async def test_a_failed_or_pointless_search_does_not_claim_absence(monkeypatch) -> None:
    async def down(*args):
        raise RuntimeError("index down")

    monkeypatch.setattr(tools_registry, "_recuperar", down)
    state = {"trace_id": "t"}
    assert not await tools_registry._no_document_covers("q", state, None)
    assert not await tools_registry._no_document_covers("q", state, "fictional_place")

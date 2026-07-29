"""Regression tests for the classification gap that motivated `system`/
`explain_previous` (ADR 41, docs/decisions.md) — now that both are
implemented (supervisor_classify v1.6.0), these assert the INTENDED
outcome of that fix, not just observed history.

Originally written pinning the PRE-fix behavior (every case here fell
into off_topic, against supervisor_classify v1.5.1) — that baseline is
what justified building ADR 41 in the first place and is preserved in
docs/decisions.md's own quote of the live output, not repeated here.
Updated in place (not a new file) once the fix shipped, same as any
other test whose expected behavior legitimately changed — only PROMPT
.md files have a "never edit after shipping" rule (src/agents/CLAUDE.md),
not tests.

Not yet re-confirmed live: v1.6.0 is a different prompt_version than the
cassettes recorded against v1.5.1, so every cassette here is a guaranteed
miss — Groq's daily quota ran out before any of these could be
re-recorded against v1.6.0 (same recurring limitation as
test_supervisor_ambiguous_cases.py). The assertions below are the
SPECIFICATION the prompt was just written to satisfy, not yet an
observed fact — a real run against v1.6.0 either confirms them or
surfaces a prompt wording gap to fix, same as any other freshly written
prompt in this project.

Same cassette discipline as tests/integration/test_graph.py (ADR 25):
`llm_cassette` records the real Groq response the first time, replays
after.
"""

import pytest

from src.agents import supervisor
from src.models.contracts import RewrittenQuestion


def _state(question: str) -> dict:
    return {
        "raw_message": question,
        "thread_id": "thread-1",
        "trace_id": "trace-1",
        "user_sub": "user-1",
        "history_window": None,
        "rewritten": RewrittenQuestion(
            standalone_question=question,
            used_history=False,
            confidence=1.0,
            interpretation_note=None,
        ),
        "question_type": "lookup",
        "country_scope": "named",
        "indicator_scope": "named",
        "region_code": None,
        "region_exclusion_hint": None,
        "prompt_versions": {},
        "token_usage": {},
    }


@pytest.mark.integration
@pytest.mark.live_llm
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "question",
    [
        "Qual foi a fórmula usada para calcular isso?",
        "Show me the calculation with the actual numbers.",
        "What is your source for that number?",
        "What documents did you base that explanation on?",
    ],
)
async def test_explain_previous_candidates_now_classify_as_explain_previous(llm_cassette, question):
    """Pre-fix (v1.5.1), all four of these fell into off_topic — a clean
    refusal, not dangerous, but a dead end for something the system
    already has the real answer to in state (ADR 40's
    method_description/formula, or a bundle's data_snapshot_id/
    cache_hit). v1.6.0's job is to route them to `explain_previous`
    instead, which reads those known facts rather than refusing."""
    result = await supervisor.run(_state(question))
    assert result["question_type"] == "explain_previous"


@pytest.mark.integration
@pytest.mark.live_llm
@pytest.mark.asyncio
async def test_system_capability_question_now_classifies_as_system(llm_cassette):
    """Pre-fix, "what can you help me with" fell into off_topic — a
    legitimate question about the system itself, refused as if it were
    unrelated. v1.6.0's `system` category should answer it instead."""
    result = await supervisor.run(_state("What can you help me with?"))
    assert result["question_type"] == "system"


@pytest.mark.integration
@pytest.mark.live_llm
@pytest.mark.asyncio
async def test_small_talk_now_classifies_as_system(llm_cassette):
    result = await supervisor.run(_state("Hello, how are you?"))
    assert result["question_type"] == "system"


@pytest.mark.integration
@pytest.mark.live_llm
@pytest.mark.asyncio
async def test_going_deeper_on_an_interpretive_claim_stays_interpretive(llm_cassette):
    """The boundary ADR 41 draws: "explain MORE about X" (not "what was
    your source") correctly reopens interpretive/Context RAG rather than
    falling into the explain_previous gap — the original answer is a
    summary of the corpus, there's almost always more to say. Confirmed
    live so the boundary isn't just asserted in the ADR's prose."""
    result = await supervisor.run(
        _state(
            "Can you explain more about why deforestation policy "
            "enforcement matters for that trend?"
        )
    )
    assert result["question_type"] == "interpretive"


@pytest.mark.integration
@pytest.mark.live_llm
@pytest.mark.asyncio
async def test_oldest_year_with_data_question_classifies_as_derived_analysis(llm_cassette):
    """Side finding, not the main point of ADR 41: this happens to route
    to derived_analysis today, not lookup — which is reassuring by
    accident, not by design. The Analysis prompt (ADR 39/40) already
    skips None values when computing, so this path gives the CORRECT
    oldest year. Had this classified as lookup instead, it would have
    reported RawDataBundle.first_year directly, which means "first year
    the API returned an entry for" (including null years), NOT "first
    year with an actual value" — a real, separate, still-open bug in
    src/tools/worldbank.py:130. Pinned here so a future prompt change
    that flips this classification to lookup gets noticed as a risk,
    not silently shipped."""
    result = await supervisor.run(
        _state("What is the oldest year that CO2 emissions per capita has data for Portugal?")
    )
    assert result["question_type"] == "derived_analysis"

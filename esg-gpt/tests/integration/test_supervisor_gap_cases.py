"""Regression tests for the classification gap that motivated `system`/
`explain_previous` (ADR 41, docs/decisions.md) — all 8 confirmed live,
2026-07-29, against supervisor_classify v1.6.1.

Originally written pinning the PRE-fix behavior (every case here fell
into off_topic, against supervisor_classify v1.5.1) — that baseline is
what justified building ADR 41 in the first place and is preserved in
docs/decisions.md's own quote of the live output, not repeated here.
Updated in place (not a new file) once the fix shipped, same as any
other test whose expected behavior legitimately changed — only PROMPT
.md files have a "never edit after shipping" rule (src/agents/CLAUDE.md),
not tests.

v1.6.0 -> v1.6.1: a first live run against Groq (llama-3.3-70b-versatile,
this project's dev-tier model, CLAUDE.md) got 6/8 right and missed 2 —
"Show me the calculation with the actual numbers" -> system instead of
explain_previous, and the oldest-year question below -> lookup instead
of derived_analysis. Re-run against gpt-5-mini (Azure Foundry, this
project's eval-tier model) got 8/8 right, 3/3 stable across repeats for
both misses — pointing at Groq-specific noise on these two phrasings,
not a structural prompt flaw (CLAUDE.md: "ALL reported H1-H4 results
come from gpt-5-mini; Groq never appears in results", so this
instability, even if real, wouldn't reach anything actually reported).
Investigating the oldest-year miss anyway surfaced a genuine, fixable
gap independent of which model hit it: derived_analysis's examples
covered extrema across COUNTRIES ("which country has the highest X")
and trends across years, but never extrema across YEARS for one country
(oldest/latest year with data) — same underlying operation, different
axis, previously uncovered by any example. v1.6.1 adds that example;
the calculation-without-a-referent case is left unaddressed since it
reads as a side effect of this test calling supervisor.run() directly
(bypassing the Contextualizer, so "the calculation" has no antecedent to
resolve) rather than a prompt gap — gpt-5-mini's 3/3 on it either way.

Same cassette discipline as tests/integration/test_graph.py (ADR 25):
`llm_cassette` records the real Groq response the first time, replays
after — recorded against v1.6.0 originally, re-recorded here against
v1.6.1 since prompt_version changed (cache key includes it, so old
cassettes are a guaranteed miss, never silently reused).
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
        "year": None,
        "year_range_start": None,
        "year_range_end": None,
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
    cache_hit). v1.6.1 correctly routes them to `explain_previous`
    instead — confirmed live against gpt-5-mini, 3/3 stable across
    repeats (module docstring: this specific phrasing wobbled once
    against Groq, treated as dev-tier model noise, not a prompt gap)."""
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
    """Side finding, not the main point of ADR 41, but the one that
    justified v1.6.1 (module docstring): this needs to route to
    derived_analysis, not lookup, on purpose now — a new explicit
    example covers "extremum over years for one country" (the underlying
    calculation, skipping years with no data, is the same reasoning as
    "which country has the highest X", just on the years axis). Matters
    because a Report that ever rendered RawDataBundle.first_year
    directly for a lookup-classified version of this question would
    report "first year the API returned an entry for" (including null
    years — src/tools/worldbank.py:130), NOT "first year with an actual
    value" — a real, separate, still-open bug. No Report exists yet to
    expose that today, but keeping this question out of the lookup path
    keeps the risk purely theoretical instead of live."""
    result = await supervisor.run(
        _state("What is the oldest year that CO2 emissions per capita has data for Portugal?")
    )
    assert result["question_type"] == "derived_analysis"

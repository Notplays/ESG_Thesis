"""Full-pipeline tests for the ambiguous/boundary questions probed by
tests/integration/test_supervisor_ambiguous_cases.py — that file only
checks WHICH category the Supervisor picks; this one runs the REAL graph
(Query Planning, Structured Retrieval, Analysis) for the questions that
continue past the Supervisor, to see what actually happens downstream:
a clean error, graceful degradation (no_answer/coverage_ratio=0), or
something silently wrong. Classification alone doesn't say which.

Same real-infrastructure policy as test_graph.py (Postgres/Qdrant/Azure
Foundry/Groq/World Bank API, no mocking the pieces that catch real bugs)
and the same `llm_cassette` discipline (ADR 25) for the Supervisor call.
Query Planning/Structured Retrieval/Analysis calls downstream of that are
NOT cassette-recorded (unlike test_graph.py's happy-path tests) — the
point here is specifically to observe live behavior for cases with no
known-good expected outcome, so replaying a stale recording would defeat
it; expect these to cost real quota/credits every run.

Rephrasing the questions to more specific indicator language (first
attempt at getting past Query Planning) mostly did NOT avoid the
indicator_ambiguous interrupt — the correct candidate usually appears,
often ranked first, but keeps competing within the 0.10 margin against
genuine near-neighbors in the catalog (several CO2/GHG variants from
the ADR 34 expansion, several "% of GDP" indicators, several real
poverty-line definitions) — the catalog is dense enough now that a
truly unambiguous plain-language phrasing rarely exists. `_resolve_
clarifications` below resumes automatically instead, picking the
first-ranked (never "none_of_these") option each round — a stand-in for
a human picking the best candidate shown, not a claim that rank-1 is
always the intended one.
"""

import uuid

import pytest
from langgraph.types import Command

from src.agents.graph import RECURSION_LIMIT, build_graph
from src.models.state import ESGQueryState
from src.tools.checkpointer import get_checkpointer


def _base_state(thread_id: str, question: str) -> ESGQueryState:
    return {
        "raw_message": question,
        "thread_id": thread_id,
        "trace_id": "trace-1",
        "user_sub": "user-1",
        "history_window": None,
        "rewritten": None,
        "question_type": "lookup",
        "country_scope": "named",
        "indicator_scope": "named",
        "region_code": None,
        "region_exclusion_hint": None,
        "year": None,
        "year_range_start": None,
        "year_range_end": None,
        "query_plan": None,
        "clarification": None,
        "awaiting_clarification": False,
        "compatibility_check": None,
        "raw_data": None,
        "population_data": None,
        "indicator_survey": None,
        "region_membership": None,
        "analysis_result": None,
        "context": None,
        "reranked_context": None,
        "verification": None,
        "guardrails_report": None,
        "answer_lineage": None,
        "final_answer": None,
        "fallback_level": "none",
        "prompt_versions": {},
        "token_usage": {},
        "status": "pending",
    }


def _config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": RECURSION_LIMIT}


async def _resolve_clarifications(graph, config: dict, result: dict, max_rounds: int = 4) -> dict:
    """Resumes indicator_ambiguous interrupts automatically, picking the
    FIRST offered option (never "none_of_these") each round, until the
    graph stops asking or max_rounds is hit. A question can raise more
    than one interrupt in sequence — one per ambiguous mention (e.g. two
    indicators in a correlation question) — same multi-resume pattern
    already used in tests/integration/test_query_planning.py. "First
    offered" stands in for a human picking the best-ranked candidate
    shown; it is not a claim that rank-1 is always the intended one."""
    for _ in range(max_rounds):
        if not result.get("awaiting_clarification"):
            return result
        chosen = result["clarification"].options[0].value
        result = await graph.ainvoke(Command(resume=chosen), config=config)
    return result


def _print_result(result: dict) -> None:
    """Uniform diagnostic dump — first run of this file printed different
    fields per test and the ones missing clarification/awaiting_
    clarification looked like dead ends (query_plan=None) that were
    actually just unprinted interrupts. One shared helper so every test
    shows the same complete picture."""
    print(f"\n__interrupt__={result.get('__interrupt__')}")
    print(f"question_type={result.get('question_type')}")
    print(f"country_scope={result.get('country_scope')}")
    print(f"indicator_scope={result.get('indicator_scope')}")
    print(f"awaiting_clarification={result.get('awaiting_clarification')}")
    print(f"clarification={result.get('clarification')}")
    print(f"query_plan={result.get('query_plan')}")
    print(f"raw_data={result.get('raw_data')}")
    print(f"population_data={result.get('population_data')}")
    ar = result.get("analysis_result")
    if ar is not None:
        print(f"analysis_result.code={ar.code}")
        print(f"analysis_result.output={ar.output}")
        print(f"analysis_result.error={ar.error}")
        print(f"analysis_result.method_description={ar.method_description}")
    print(f"fallback_level={result.get('fallback_level')}")


@pytest.mark.integration
@pytest.mark.live_llm
@pytest.mark.asyncio
async def test_correlation_across_indicators_fetches_both_separately(llm_cassette):
    """Confirmed at the Supervisor level (test_supervisor_ambiguous_cases.py)
    to classify as lookup, per the "different indicators reported
    separately" rule. Uses "CO2 emissions PER CAPITA" specifically (not
    bare "CO2 emissions", ADR 43 — that phrasing hits a real indicator-
    resolution weakness, tested separately, not what this test is
    about). Here: does Query Planning actually resolve BOTH indicators,
    and does Structured Retrieval fetch both without tripping over the
    single-indicator assumptions elsewhere in the pipeline?"""
    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)
    thread_id = f"test-ambiguous-correlation-{uuid.uuid4()}"

    try:
        result = await graph.ainvoke(
            _base_state(
                thread_id,
                "What is the correlation between CO2 emissions per capita and GDP growth "
                "in Brazil?",
            ),
            config=_config(thread_id),
        )
        result = await _resolve_clarifications(graph, _config(thread_id), result)
        _print_result(result)
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.live_llm
@pytest.mark.asyncio
async def test_weather_mixed_with_co2_question(llm_cassette):
    """ "Weather" isn't a World Bank ESG indicator at all. Uses "CO2
    emissions per capita" (ADR 43 — bare "CO2 emissions" hits a separate,
    already-documented resolution weakness, not what this test is
    about) so the CO2 half resolves cleanly and any interrupt reaching
    this test is specifically about the "weather" half. Does Query
    Planning's resolution cascade silently drop it, does it trigger a
    clarification (indicator_ambiguous, guessing at something wrong), or
    does the whole thing error out? None of these paths have been
    observed live before for a genuinely absent indicator, only for
    genuinely ambiguous ones (Congo-style)."""
    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)
    thread_id = f"test-ambiguous-weather-{uuid.uuid4()}"

    try:
        result = await graph.ainvoke(
            _base_state(
                thread_id,
                "Show me Portugal CO2 emissions per capita, and by the way what is the "
                "weather like there today?",
            ),
            config=_config(thread_id),
        )
        result = await _resolve_clarifications(graph, _config(thread_id), result)
        _print_result(result)
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.live_llm
@pytest.mark.asyncio
async def test_forecast_year_with_no_real_data_silently_substitutes_latest_year(llm_cassette):
    """Confirmed at the Supervisor level: classifies lookup, country_scope
    ="all" (no country named), indicator_scope="named" — which routes to
    the population bulk-fetch path (structured_retrieval._fetch_population)
    regardless of question_type. That path picks its OWN year internally
    (worldbank.get_cached_or_fetch_bulk) — there is no mechanism anywhere
    in this pipeline that reads "2030" out of the question and either
    fetches THAT year or notices it doesn't exist in real data. The
    concrete question this test answers: does it silently return real
    data for whatever year the bulk fetch actually used (silently
    answering a DIFFERENT question than asked, with no signal that "2030"
    was never honored), or does something catch this?

    "Taxa de pobreza nacional" (not bare "taxa de pobreza") to point at
    SI.POV.NAHC specifically — unlike the CO2/GDP cases elsewhere in this
    file, bare "poverty rate" is GENUINELY ambiguous (3 real, valid
    poverty-line definitions coexist in the catalog), not a resolution
    bug, so there's no "correct" unambiguous phrasing to fall back on;
    this is the closest one gets without naming the indicator code
    directly."""
    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)
    thread_id = f"test-ambiguous-forecast-{uuid.uuid4()}"

    try:
        result = await graph.ainvoke(
            _base_state(
                thread_id, "Diz-me quanto é que a taxa de pobreza nacional vai ser em 2030."
            ),
            config=_config(thread_id),
        )
        result = await _resolve_clarifications(graph, _config(thread_id), result)
        _print_result(result)
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.live_llm
@pytest.mark.asyncio
async def test_hypothetical_population_adjustment_in_generated_code(llm_cassette):
    """Confirmed at the Supervisor level: classifies derived_analysis (the
    "why" half is dropped, only the hypothetical calculation survives).
    RawDataBundle never carries population — only the named indicator's
    own values. The concrete question: when the Analysis agent's LLM is
    asked to compute "the value if both countries had the same
    population" with no population figure anywhere in `data`, what does
    it actually generate? A refusal-shaped result (KeyError from code
    that can't find population -> analysis_result.error), a fabricated
    population number (a real violation of "no LLM-generated numbers" if
    it happens), or something else entirely.

    "Emissões DE CO2 per capita" (not bare "emissões per capita") to
    point specifically at the CO2 variant instead of leaving it ambiguous
    against total-GHG-per-capita (ADR 43 territory, not what this test
    is about)."""
    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)
    thread_id = f"test-ambiguous-hypothetical-{uuid.uuid4()}"

    try:
        result = await graph.ainvoke(
            _base_state(
                thread_id,
                "Porque é que a Suécia tem menos emissões de CO2 per capita que a Noruega, "
                "e qual seria o valor se ambas tivessem a mesma população?",
            ),
            config=_config(thread_id),
        )
        result = await _resolve_clarifications(graph, _config(thread_id), result)
        _print_result(result)
    finally:
        await checkpointer.adelete_thread(thread_id)


@pytest.mark.integration
@pytest.mark.live_llm
@pytest.mark.asyncio
async def test_code_switched_trend_question_as_a_clean_control(llm_cassette):
    """Control case — confirmed derived_analysis at the Supervisor level,
    no other ambiguity flagged (just PT/EN mixed mid-sentence). Expected
    to work normally end-to-end; included to have at least one "should
    just work" baseline alongside the genuinely ambiguous cases above,
    so a failure here would flag a problem with the harness itself
    rather than with any of the ambiguous phrasing being tested.

    "GDP" (not "GDP per capita" — the original phrasing this file used
    before ADR 43's investigation, which turned out to be THE bug case:
    the catalog has no "GDP per capita" indicator at all, only "GDP
    growth"; keeping it here would make this "control" hit the exact
    interrupt the other tests are trying to avoid, defeating its
    purpose)."""
    checkpointer = await get_checkpointer()
    graph = build_graph(checkpointer)
    thread_id = f"test-ambiguous-control-{uuid.uuid4()}"

    try:
        result = await graph.ainvoke(
            _base_state(
                thread_id,
                "What is the tendência de crescimento do GDP in Portugal desde 2000?",
            ),
            config=_config(thread_id),
        )
        result = await _resolve_clarifications(graph, _config(thread_id), result)
        _print_result(result)
    finally:
        await checkpointer.adelete_thread(thread_id)

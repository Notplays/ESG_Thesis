"""Unit tests for src/agents/structured_retrieval.py (Fase 2.11,
IMPLEMENTATION_PLAN.md — ADR 22).

Only `run()` is covered here — `confirm_low_coverage()` calls interrupt(),
which needs a real compiled graph + checkpointer to mean anything; that
round trip is covered in tests/integration/test_structured_retrieval.py,
mirroring the split already used for contextualizer.py/query_planning.py.

Patches src.tools.worldbank at its module (not the bound name) — same
convention/reason as the CI fix earlier this session (git log: "patch
embed via module reference, not bound name").
"""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from src.agents import structured_retrieval
from src.models.contracts import QueryPlan, ResolvedEntity, RewrittenQuestion
from src.tools.worldbank import CachedWorldBankData


def _base_state(plan: QueryPlan, **overrides) -> dict:
    state = {
        "raw_message": "irrelevante para este agente",
        "thread_id": "thread-1",
        "trace_id": "trace-1",
        "user_sub": "user-1",
        "history_window": None,
        "rewritten": RewrittenQuestion(
            standalone_question="irrelevante",
            used_history=False,
            confidence=1.0,
            interpretation_note=None,
        ),
        "question_type": "lookup",
        "country_scope": "named",
        "indicator_scope": "named",
        "region_code": None,
        "region_exclusion_hint": None,
        "query_plan": plan,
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
        "fallback_level": "none",
        "prompt_versions": {},
        "token_usage": {},
        "status": "pending",
    }
    state.update(overrides)
    return state


def _plan(indicator_codes: list[str], country_codes: list[str]) -> QueryPlan:
    return QueryPlan(
        indicators=[
            ResolvedEntity(code=c, resolution_method="exact", score=1.0, margin=1.0)
            for c in indicator_codes
        ],
        countries=[
            ResolvedEntity(code=c, resolution_method="exact", score=1.0, margin=1.0)
            for c in country_codes
        ],
    )


def _cached(indicator_code: str, country_code: str, coverage_ratio: float) -> CachedWorldBankData:
    return {
        "indicator_code": indicator_code,
        "country_code": country_code,
        "values": {"2021": 1.0 if coverage_ratio > 0 else None},
        "coverage_ratio": coverage_ratio,
        "first_year": 2021,
        "last_year": 2021,
        "cache_hit": False,
        "data_snapshot_id": f"snap-{indicator_code}-{country_code}",
    }


@pytest.mark.asyncio
async def test_run_full_coverage_no_clarification():
    plan = _plan(["EN.ATM.CO2E.PC"], ["BRA"])
    with patch(
        "src.tools.worldbank.get_cached_or_fetch",
        AsyncMock(return_value=_cached("EN.ATM.CO2E.PC", "BRA", 1.0)),
    ):
        result = await structured_retrieval.run(_base_state(plan))

    assert result["fallback_level"] == "none"
    assert result["awaiting_clarification"] is False
    assert result["clarification"] is None
    assert len(result["raw_data"]) == 1
    assert result["raw_data"][0].indicator_code == "EN.ATM.CO2E.PC"
    assert result["raw_data"][0].country_code == "BRA"


@pytest.mark.asyncio
async def test_run_partial_coverage_flags_without_blocking():
    plan = _plan(["EN.ATM.CO2E.PC"], ["BRA"])
    with patch(
        "src.tools.worldbank.get_cached_or_fetch",
        AsyncMock(return_value=_cached("EN.ATM.CO2E.PC", "BRA", 0.7)),
    ):
        result = await structured_retrieval.run(_base_state(plan))

    assert result["fallback_level"] == "partial"
    assert result["awaiting_clarification"] is False


@pytest.mark.asyncio
async def test_run_low_coverage_triggers_clarification():
    plan = _plan(["EN.ATM.CO2E.PC"], ["TUV"])
    with patch(
        "src.tools.worldbank.get_cached_or_fetch",
        AsyncMock(return_value=_cached("EN.ATM.CO2E.PC", "TUV", 0.3)),
    ):
        result = await structured_retrieval.run(_base_state(plan))

    assert result["awaiting_clarification"] is True
    assert result["clarification"].type == "low_coverage"
    assert {opt.value for opt in result["clarification"].options} == {"proceed", "refine"}


@pytest.mark.asyncio
async def test_run_zero_coverage_is_immediate_no_clarification():
    plan = _plan(["EN.ATM.CO2E.PC"], ["ATA"])
    with patch(
        "src.tools.worldbank.get_cached_or_fetch",
        AsyncMock(return_value=_cached("EN.ATM.CO2E.PC", "ATA", 0.0)),
    ):
        result = await structured_retrieval.run(_base_state(plan))

    assert result["fallback_level"] == "no_answer"
    assert result["awaiting_clarification"] is False
    assert result["clarification"] is None


def _cached_years(
    indicator_code: str, country_code: str, values: dict[str, float | None]
) -> CachedWorldBankData:
    non_null = sum(1 for v in values.values() if v is not None)
    return {
        "indicator_code": indicator_code,
        "country_code": country_code,
        "values": values,
        "coverage_ratio": non_null / len(values) if values else 0.0,
        "first_year": min((int(y) for y, v in values.items() if v is not None), default=None),
        "last_year": max((int(y) for y, v in values.items() if v is not None), default=None),
        "cache_hit": False,
        "data_snapshot_id": f"snap-{indicator_code}-{country_code}",
    }


@pytest.mark.asyncio
async def test_run_year_range_with_no_real_data_anywhere_is_no_answer():
    """ADR 48 — intervalo pedido ("2015 a 2020") mas NENHUM ano lá dentro
    tem dado real: nada honesto para mostrar dentro do que foi pedido."""
    plan = _plan(["EN.ATM.CO2E.PC"], ["BRA"])
    plan = plan.model_copy(update={"year_range_start": 2015, "year_range_end": 2020})
    values = {str(y): None for y in range(2010, 2023)}
    with patch(
        "src.tools.worldbank.get_cached_or_fetch",
        AsyncMock(return_value=_cached_years("EN.ATM.CO2E.PC", "BRA", values)),
    ):
        result = await structured_retrieval.run(_base_state(plan))

    assert result["fallback_level"] == "no_answer"


@pytest.mark.asyncio
async def test_run_year_range_partially_covered_is_not_blocked():
    """ADR 48 — mais brando que o ano único (ADR 45) de propósito: anos
    individuais em falta DENTRO do intervalo pedido não bloqueiam nada,
    só ficam N/A na série (invariante #4) — só bloqueia se o intervalo
    inteiro estiver vazio (ver teste acima)."""
    plan = _plan(["EN.ATM.CO2E.PC"], ["BRA"])
    plan = plan.model_copy(update={"year_range_start": 2015, "year_range_end": 2020})
    values = {str(y): None for y in range(2010, 2023)}
    values["2018"] = 4.2  # só um ano real dentro do intervalo pedido
    with patch(
        "src.tools.worldbank.get_cached_or_fetch",
        AsyncMock(return_value=_cached_years("EN.ATM.CO2E.PC", "BRA", values)),
    ):
        result = await structured_retrieval.run(_base_state(plan))

    assert result["fallback_level"] != "no_answer"


@pytest.mark.asyncio
async def test_run_fetches_cartesian_product_of_indicators_and_countries():
    plan = _plan(["IND.A", "IND.B"], ["BRA", "PRT"])
    mock_fetch = AsyncMock(side_effect=lambda ind, ctry: _cached(ind, ctry, 1.0))
    with patch("src.tools.worldbank.get_cached_or_fetch", mock_fetch):
        result = await structured_retrieval.run(_base_state(plan))

    assert mock_fetch.await_count == 4
    called_pairs = {call.args for call in mock_fetch.await_args_list}
    assert called_pairs == {
        ("IND.A", "BRA"),
        ("IND.A", "PRT"),
        ("IND.B", "BRA"),
        ("IND.B", "PRT"),
    }
    assert len(result["raw_data"]) == 4


@pytest.mark.asyncio
async def test_run_worst_bundle_drives_decision_even_if_others_are_full():
    plan = _plan(["EN.ATM.CO2E.PC"], ["BRA", "TUV"])

    async def fetch(indicator_code, country_code):
        ratio = 1.0 if country_code == "BRA" else 0.2
        return _cached(indicator_code, country_code, ratio)

    with patch("src.tools.worldbank.get_cached_or_fetch", AsyncMock(side_effect=fetch)):
        result = await structured_retrieval.run(_base_state(plan))

    assert result["awaiting_clarification"] is True
    assert result["clarification"].type == "low_coverage"
    assert len(result["raw_data"]) == 2


# --- ADR 24: âmbito populacional (country_scope="all"/"region") ---


def _plan_all(indicator_code: str) -> QueryPlan:
    indicator = ResolvedEntity(
        code=indicator_code, resolution_method="exact", score=1.0, margin=1.0
    )
    return QueryPlan(indicators=[indicator], countries=[], country_scope="all")


def _plan_region(
    indicator_code: str, region_code: str, exclusions: list[str] | None = None
) -> QueryPlan:
    indicator = ResolvedEntity(
        code=indicator_code, resolution_method="exact", score=1.0, margin=1.0
    )
    return QueryPlan(
        indicators=[indicator],
        countries=[],
        country_scope="region",
        region_code=region_code,
        region_exclusions=[
            ResolvedEntity(code=c, resolution_method="exact", score=1.0, margin=1.0)
            for c in (exclusions or [])
        ],
    )


@pytest.mark.asyncio
async def test_run_population_all_scope_full_coverage():
    plan = _plan_all("EN.ATM.CO2E.PC")
    with patch(
        "src.tools.worldbank.get_cached_or_fetch_bulk",
        AsyncMock(return_value=({"BRA": 1.0, "PRT": 2.0}, 2024, 1.0, False)),
    ) as mock_bulk:
        result = await structured_retrieval.run(_base_state(plan))

    mock_bulk.assert_awaited_once_with("EN.ATM.CO2E.PC", None, requested_year=None)
    assert result["fallback_level"] == "none"
    assert result["awaiting_clarification"] is False
    bundle = result["population_data"]
    assert bundle.indicator_code == "EN.ATM.CO2E.PC"
    assert bundle.year == 2024
    assert bundle.values == {"BRA": 1.0, "PRT": 2.0}
    assert result["raw_data"] is None


@pytest.mark.asyncio
async def test_run_population_region_scope_resolves_members_minus_exclusions():
    plan = _plan_region("EN.ATM.CO2E.PC", "EU", exclusions=["ESP"])
    with (
        patch("src.tools.regions.get_region_members", return_value=["FRA", "DEU"]) as mock_members,
        patch(
            "src.tools.worldbank.get_cached_or_fetch_bulk",
            AsyncMock(return_value=({"FRA": 1.0, "DEU": 2.0}, 2024, 1.0, False)),
        ) as mock_bulk,
    ):
        result = await structured_retrieval.run(_base_state(plan))

    mock_members.assert_called_once_with("EU", exclude={"ESP"})
    mock_bulk.assert_awaited_once_with("EN.ATM.CO2E.PC", ["FRA", "DEU"], requested_year=None)
    assert result["population_data"].values == {"FRA": 1.0, "DEU": 2.0}


@pytest.mark.asyncio
async def test_run_population_low_coverage_triggers_clarification():
    plan = _plan_all("EN.ATM.CO2E.PC")
    with patch(
        "src.tools.worldbank.get_cached_or_fetch_bulk",
        AsyncMock(return_value=({"BRA": 1.0}, 2024, 0.3, False)),
    ):
        result = await structured_retrieval.run(_base_state(plan))

    assert result["awaiting_clarification"] is True
    assert result["clarification"].type == "low_coverage"
    assert {opt.value for opt in result["clarification"].options} == {"proceed", "refine"}


@pytest.mark.asyncio
async def test_run_population_zero_coverage_is_immediate_no_clarification():
    plan = _plan_all("EN.ATM.CO2E.PC")
    with patch(
        "src.tools.worldbank.get_cached_or_fetch_bulk",
        AsyncMock(return_value=({}, 2024, 0.0, False)),
    ):
        result = await structured_retrieval.run(_base_state(plan))

    assert result["fallback_level"] == "no_answer"
    assert result["awaiting_clarification"] is False
    assert result["clarification"] is None


# --- ADR 28: indicator_scope="all" (sondagem por país, direção inversa do ADR 24) ---


def _plan_survey(country_code: str) -> QueryPlan:
    country = ResolvedEntity(code=country_code, resolution_method="exact", score=1.0, margin=1.0)
    return QueryPlan(indicators=[], countries=[country], indicator_scope="all")


def _cached_survey(
    indicator_code: str, country_code: str, values: dict[str, float | None], *, cache_hit: bool
) -> CachedWorldBankData:
    non_null_years = [y for y, v in values.items() if v is not None]
    return {
        "indicator_code": indicator_code,
        "country_code": country_code,
        "values": values,
        "coverage_ratio": (len(non_null_years) / len(values)) if values else 0.0,
        "first_year": min((int(y) for y in non_null_years), default=None),
        "last_year": max((int(y) for y in non_null_years), default=None),
        "cache_hit": cache_hit,
        "data_snapshot_id": f"snap-{indicator_code}-{country_code}",
    }


@pytest.mark.asyncio
async def test_run_indicator_survey_picks_latest_value_per_indicator():
    plan = _plan_survey("PRT")

    async def fetch(indicator_code, country_code):
        return _cached_survey(
            indicator_code, country_code, {"2020": 1.0, "2021": 2.0}, cache_hit=False
        )

    with (
        patch("src.tools.worldbank.list_catalog_codes", AsyncMock(return_value=["IND.A", "IND.B"])),
        patch("src.tools.worldbank.get_cached_or_fetch", AsyncMock(side_effect=fetch)),
    ):
        result = await structured_retrieval.run(_base_state(plan))

    survey = result["indicator_survey"]
    assert survey.country_code == "PRT"
    assert survey.values == {"IND.A": 2.0, "IND.B": 2.0}  # ano mais recente (2021), não o 1º
    assert survey.coverage_ratio == 1.0
    assert survey.cache_hit is False
    assert result["fallback_level"] == "none"
    assert result["raw_data"] is None
    assert result["population_data"] is None


@pytest.mark.asyncio
async def test_run_indicator_survey_cache_hit_true_only_if_all_hit():
    plan = _plan_survey("PRT")

    async def fetch(indicator_code, country_code):
        return _cached_survey(
            indicator_code, country_code, {"2021": 1.0}, cache_hit=(indicator_code == "IND.A")
        )

    with (
        patch("src.tools.worldbank.list_catalog_codes", AsyncMock(return_value=["IND.A", "IND.B"])),
        patch("src.tools.worldbank.get_cached_or_fetch", AsyncMock(side_effect=fetch)),
    ):
        result = await structured_retrieval.run(_base_state(plan))

    assert result["indicator_survey"].cache_hit is False  # IND.B não veio de cache


@pytest.mark.asyncio
async def test_run_indicator_survey_low_coverage_triggers_clarification():
    plan = _plan_survey("TUV")

    async def fetch(indicator_code, country_code):
        values = {"2021": 1.0} if indicator_code == "IND.A" else {"2021": None}
        return _cached_survey(indicator_code, country_code, values, cache_hit=False)

    with (
        patch(
            "src.tools.worldbank.list_catalog_codes",
            AsyncMock(return_value=["IND.A", "IND.B", "IND.C", "IND.D"]),
        ),
        patch("src.tools.worldbank.get_cached_or_fetch", AsyncMock(side_effect=fetch)),
    ):
        result = await structured_retrieval.run(_base_state(plan))

    assert result["awaiting_clarification"] is True
    assert result["clarification"].type == "low_coverage"
    assert {opt.value for opt in result["clarification"].options} == {"proceed", "refine"}


@pytest.mark.asyncio
async def test_run_indicator_survey_zero_coverage_is_immediate_no_clarification():
    plan = _plan_survey("ATA")

    async def fetch(indicator_code, country_code):
        return _cached_survey(indicator_code, country_code, {"2021": None}, cache_hit=False)

    with (
        patch("src.tools.worldbank.list_catalog_codes", AsyncMock(return_value=["IND.A"])),
        patch("src.tools.worldbank.get_cached_or_fetch", AsyncMock(side_effect=fetch)),
    ):
        result = await structured_retrieval.run(_base_state(plan))

    assert result["fallback_level"] == "no_answer"
    assert result["awaiting_clarification"] is False
    assert result["clarification"] is None


@pytest.mark.asyncio
async def test_run_indicator_survey_never_exceeds_concurrency_limit():
    """ADR 35 — achado ao vivo ao crescer o catálogo para 118: fan-out
    paralelo sem limite esgotava o pool de ligações do Redis/Postgres.
    Simula um catálogo maior que SURVEY_FETCH_CONCURRENCY e mede o pico
    real de chamadas em voo simultâneas."""
    codes = [f"IND.{i}" for i in range(structured_retrieval.SURVEY_FETCH_CONCURRENCY * 3)]
    in_flight = 0
    peak_in_flight = 0

    async def fetch(indicator_code, country_code):
        nonlocal in_flight, peak_in_flight
        in_flight += 1
        peak_in_flight = max(peak_in_flight, in_flight)
        await asyncio.sleep(0)  # cede controlo, deixa outras corotinas arrancar
        in_flight -= 1
        return _cached_survey(indicator_code, country_code, {"2021": 1.0}, cache_hit=False)

    with (
        patch("src.tools.worldbank.list_catalog_codes", AsyncMock(return_value=codes)),
        patch("src.tools.worldbank.get_cached_or_fetch", AsyncMock(side_effect=fetch)),
    ):
        result = await structured_retrieval.run(_base_state(_plan_survey("PRT")))

    assert peak_in_flight <= structured_retrieval.SURVEY_FETCH_CONCURRENCY
    assert len(result["indicator_survey"].values) == len(codes)


# --- ADR 36: indicator_scope="none" ("que países há na UE") ---


def _plan_membership(region_code: str, exclusions: list[str] | None = None) -> QueryPlan:
    return QueryPlan(
        indicators=[],
        countries=[],
        indicator_scope="none",
        country_scope="region",
        region_code=region_code,
        region_exclusions=[
            ResolvedEntity(code=c, resolution_method="exact", score=1.0, margin=1.0)
            for c in (exclusions or [])
        ],
    )


@pytest.mark.asyncio
async def test_run_region_membership_returns_bundle_no_network_call():
    """Sem chamada ao World Bank nenhuma — só regions/resolution (dados
    estáticos já em memória)."""
    with (
        patch(
            "src.tools.regions.get_region_members",
            return_value=["FRA", "DEU"],
        ) as mock_members,
        patch(
            "src.tools.resolution.country_names",
            return_value={"FRA": "France", "DEU": "Germany"},
        ),
        patch("src.tools.worldbank.get_cached_or_fetch", AsyncMock()) as mock_fetch,
    ):
        result = await structured_retrieval.run(_base_state(_plan_membership("EU")))

    mock_fetch.assert_not_awaited()
    mock_members.assert_called_once_with("EU", exclude=set())
    bundle = result["region_membership"]
    assert bundle.region_code == "EU"
    assert bundle.members == {"FRA": "France", "DEU": "Germany"}
    assert bundle.count == 2
    assert result["fallback_level"] == "none"
    assert result["awaiting_clarification"] is False
    assert result["raw_data"] is None
    assert result["population_data"] is None
    assert result["indicator_survey"] is None


@pytest.mark.asyncio
async def test_run_region_membership_applies_exclusions():
    with (
        patch("src.tools.regions.get_region_members", return_value=["FRA"]) as mock_members,
        patch("src.tools.resolution.country_names", return_value={"FRA": "France"}),
    ):
        result = await structured_retrieval.run(_base_state(_plan_membership("EU", ["ESP"])))

    mock_members.assert_called_once_with("EU", exclude={"ESP"})
    assert result["region_membership"].members == {"FRA": "France"}


@pytest.mark.asyncio
async def test_run_region_membership_falls_back_to_code_when_name_unknown():
    """country_names pode não ter o código (dado estático incompleto) —
    nunca deve deixar um membro sem rótulo nenhum."""
    with (
        patch("src.tools.regions.get_region_members", return_value=["XKX"]),
        patch("src.tools.resolution.country_names", return_value={}),
    ):
        result = await structured_retrieval.run(_base_state(_plan_membership("EU")))

    assert result["region_membership"].members == {"XKX": "XKX"}

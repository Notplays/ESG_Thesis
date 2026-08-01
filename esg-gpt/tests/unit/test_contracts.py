"""Unit tests for src/models/contracts.py (Fase 2.1, IMPLEMENTATION_PLAN.md).

Only the 6 contracts Fase 2 fills in are tested — the rest are still empty
stubs (Fase 3-5).
"""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from src.models.contracts import (
    ClarificationOption,
    ClarificationRequest,
    CompatibilityCheck,
    IndicatorSurveyBundle,
    QueryPlan,
    RawDataBundle,
    RegionMembershipBundle,
    ResolvedEntity,
    RewrittenQuestion,
    Turn,
)


def test_turn_accepts_valid_roles():
    turn = Turn(role="user", content="olá", timestamp=datetime.now(UTC))
    assert turn.role == "user"


def test_turn_rejects_invalid_role():
    with pytest.raises(ValidationError):
        Turn(role="system", content="x", timestamp=datetime.now(UTC))


def test_rewritten_question_confidence_bounds():
    rq = RewrittenQuestion(
        standalone_question="Qual a população de Portugal em 2022?",
        used_history=True,
        confidence=0.9,
        interpretation_note="Assumi que 'lá' se refere a Portugal.",
    )
    assert rq.confidence == 0.9


def test_rewritten_question_confidence_out_of_bounds_rejected():
    with pytest.raises(ValidationError):
        RewrittenQuestion(
            standalone_question="x",
            used_history=False,
            confidence=1.5,
        )


def test_rewritten_question_interpretation_note_optional():
    rq = RewrittenQuestion(standalone_question="x", used_history=False, confidence=1.0)
    assert rq.interpretation_note is None


def test_clarification_request_valid_type():
    req = ClarificationRequest(
        type="indicator_ambiguous",
        options=[
            ClarificationOption(value="EN.ATM.CO2E.PC", label="CO2 emissions per capita"),
            ClarificationOption(value="EN.ATM.CO2E.KT", label="CO2 emissions (kt)"),
        ],
        trace_id="trace-123",
    )
    assert len(req.options) == 2


def test_clarification_request_rejects_unknown_type():
    with pytest.raises(ValidationError):
        ClarificationRequest(type="not_a_real_type", options=[], trace_id="t")


def test_query_plan_single_entity():
    plan = QueryPlan(
        indicators=[
            ResolvedEntity(code="SP.POP.TOTL", resolution_method="exact", score=1.0, margin=1.0)
        ],
        countries=[ResolvedEntity(code="BR", resolution_method="exact", score=1.0, margin=1.0)],
    )
    assert plan.indicators[0].resolution_method == "exact"


def test_query_plan_multi_entity_comparison():
    plan = QueryPlan(
        indicators=[
            ResolvedEntity(code="EN.ATM.CO2E.PC", resolution_method="exact", score=1.0, margin=1.0)
        ],
        countries=[
            ResolvedEntity(code="BRA", resolution_method="exact", score=1.0, margin=1.0),
            ResolvedEntity(code="IND", resolution_method="exact", score=1.0, margin=1.0),
        ],
    )
    assert len(plan.countries) == 2


def test_query_plan_rejects_empty_indicators():
    with pytest.raises(ValidationError):
        QueryPlan(
            indicators=[],
            countries=[ResolvedEntity(code="BR", resolution_method="exact", score=1.0, margin=1.0)],
        )


def test_query_plan_indicator_scope_all_valid():
    """ADR 28 — indicator_scope="all" precisa de país nomeado, indicators
    vazio."""
    plan = QueryPlan(
        indicators=[],
        countries=[ResolvedEntity(code="PRT", resolution_method="exact", score=1.0, margin=1.0)],
        indicator_scope="all",
    )
    assert plan.indicators == []
    assert plan.countries[0].code == "PRT"


def test_query_plan_rejects_indicator_scope_all_with_indicators_set():
    with pytest.raises(ValidationError):
        QueryPlan(
            indicators=[
                ResolvedEntity(code="SP.POP.TOTL", resolution_method="exact", score=1.0, margin=1.0)
            ],
            countries=[
                ResolvedEntity(code="PRT", resolution_method="exact", score=1.0, margin=1.0)
            ],
            indicator_scope="all",
        )


def test_query_plan_rejects_indicator_scope_all_with_country_scope_not_named():
    """ADR 28 — "dá-me tudo sobre todos" (ADR 18 decisão 1) não tem
    resposta razoável; o routing do grafo já trava isto mais cedo, este
    validador é defesa em profundidade."""
    with pytest.raises(ValidationError):
        QueryPlan(indicators=[], countries=[], indicator_scope="all", country_scope="all")


def _base_plan_kwargs() -> dict:
    return {
        "indicators": [
            ResolvedEntity(code="SP.POP.TOTL", resolution_method="exact", score=1.0, margin=1.0)
        ],
        "countries": [ResolvedEntity(code="PRT", resolution_method="exact", score=1.0, margin=1.0)],
    }


def test_query_plan_accepts_year_range():
    plan = QueryPlan(**_base_plan_kwargs(), year_range_start=2015, year_range_end=2020)
    assert (plan.year_range_start, plan.year_range_end) == (2015, 2020)


def test_query_plan_rejects_year_range_start_only():
    """ADR 48 — start/end são "ambos preenchidos ou ambos null", nunca
    um sozinho (a validação a jusante precisa dos dois extremos)."""
    with pytest.raises(ValidationError):
        QueryPlan(**_base_plan_kwargs(), year_range_start=2015)


def test_query_plan_rejects_year_range_end_before_start():
    with pytest.raises(ValidationError):
        QueryPlan(**_base_plan_kwargs(), year_range_start=2020, year_range_end=2015)


def test_query_plan_rejects_year_and_year_range_together():
    """ADR 48 — mutuamente exclusivos: o Supervisor extrai um ano
    específico OU um intervalo, nunca os dois na mesma pergunta."""
    with pytest.raises(ValidationError):
        QueryPlan(**_base_plan_kwargs(), year=2021, year_range_start=2015, year_range_end=2020)


def test_indicator_survey_bundle_shape():
    bundle = IndicatorSurveyBundle(
        country_code="PRT",
        values={"EN.ATM.CO2E.PC": 4.2, "SI.POV.GINI": None},
        coverage_ratio=0.5,
        cache_hit=False,
    )
    assert bundle.values["SI.POV.GINI"] is None
    assert bundle.coverage_ratio == 0.5


def test_query_plan_indicator_scope_none_valid():
    """ADR 36 — "que países há na UE" — precisa de country_scope="region",
    indicators/countries vazios."""
    plan = QueryPlan(
        indicators=[],
        countries=[],
        indicator_scope="none",
        country_scope="region",
        region_code="EU",
    )
    assert plan.indicator_scope == "none"
    assert plan.region_code == "EU"


def test_query_plan_rejects_indicator_scope_none_with_country_scope_not_region():
    with pytest.raises(ValidationError):
        QueryPlan(indicators=[], countries=[], indicator_scope="none", country_scope="all")


def test_query_plan_rejects_indicator_scope_none_with_indicators_set():
    with pytest.raises(ValidationError):
        QueryPlan(
            indicators=[
                ResolvedEntity(code="SP.POP.TOTL", resolution_method="exact", score=1.0, margin=1.0)
            ],
            countries=[],
            indicator_scope="none",
            country_scope="region",
            region_code="EU",
        )


def test_region_membership_bundle_shape():
    bundle = RegionMembershipBundle(
        region_code="EU",
        members={"PRT": "Portugal", "DEU": "Germany"},
        count=2,
    )
    assert bundle.members["PRT"] == "Portugal"
    assert bundle.count == 2


def test_resolved_entity_rejects_invalid_resolution_method():
    with pytest.raises(ValidationError):
        ResolvedEntity(code="SP.POP.TOTL", resolution_method="guess", score=0.9, margin=0.2)


def test_compatibility_check_reason_optional():
    check = CompatibilityCheck(compatible=True)
    assert check.reason is None


def test_raw_data_bundle_matches_worldbank_shape():
    bundle = RawDataBundle(
        indicator_code="EN.ATM.CO2E.PC",
        country_code="BRA",
        values={"2021": 209550294.0, "2020": None},
        coverage_ratio=0.5,
        first_year=2020,
        last_year=2021,
        cache_hit=True,
        data_snapshot_id="snapshot-1",
    )
    assert bundle.values["2020"] is None
    assert bundle.coverage_ratio == 0.5


def test_raw_data_bundle_coverage_ratio_bounds():
    with pytest.raises(ValidationError):
        RawDataBundle(
            indicator_code="EN.ATM.CO2E.PC",
            country_code="BRA",
            values={},
            coverage_ratio=1.5,
            first_year=None,
            last_year=None,
            cache_hit=False,
            data_snapshot_id="snapshot-1",
        )

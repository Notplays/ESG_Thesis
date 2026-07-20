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
    QueryPlan,
    RawDataBundle,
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


def test_query_plan_score_and_margin():
    plan = QueryPlan(
        indicator_code="SP.POP.TOTL",
        country_code="BR",
        resolution_method="exact",
        score=1.0,
        margin=1.0,
    )
    assert plan.resolution_method == "exact"


def test_query_plan_rejects_invalid_resolution_method():
    with pytest.raises(ValidationError):
        QueryPlan(
            indicator_code="SP.POP.TOTL",
            country_code="BR",
            resolution_method="guess",
            score=0.9,
            margin=0.2,
        )


def test_compatibility_check_reason_optional():
    check = CompatibilityCheck(compatible=True)
    assert check.reason is None


def test_raw_data_bundle_matches_worldbank_shape():
    bundle = RawDataBundle(
        values={"2021": 209550294.0, "2020": None},
        coverage_ratio=0.5,
        first_year=2020,
        last_year=2021,
        cache_hit=True,
    )
    assert bundle.values["2020"] is None
    assert bundle.coverage_ratio == 0.5


def test_raw_data_bundle_coverage_ratio_bounds():
    with pytest.raises(ValidationError):
        RawDataBundle(
            values={},
            coverage_ratio=1.5,
            first_year=None,
            last_year=None,
            cache_hit=False,
        )

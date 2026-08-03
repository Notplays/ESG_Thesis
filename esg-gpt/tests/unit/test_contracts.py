"""Unit tests for src/models/contracts.py (Fase 2.1, IMPLEMENTATION_PLAN.md).

QueryPlan/ResolvedEntity/CompatibilityCheck were removed from contracts.py —
they had no producer left once the fixed Supervisor/Query Planning routing
was replaced by the LLM-first tool-calling agent (see the ADR superseding
ADR 38, docs/decisions.md); the resolution cascade logic they used to carry
now lives directly in src/agents/tools_registry.py, returning plain dicts to
the LLM instead of a shared Pydantic plan object.
"""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from src.models.contracts import (
    ClarificationOption,
    ClarificationRequest,
    IndicatorSurveyBundle,
    RawDataBundle,
    RegionMembershipBundle,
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


def test_indicator_survey_bundle_shape():
    bundle = IndicatorSurveyBundle(
        country_code="PRT",
        values={"EN.ATM.CO2E.PC": 4.2, "SI.POV.GINI": None},
        coverage_ratio=0.5,
        cache_hit=False,
    )
    assert bundle.values["SI.POV.GINI"] is None
    assert bundle.coverage_ratio == 0.5


def test_region_membership_bundle_shape():
    bundle = RegionMembershipBundle(
        region_code="EU",
        members={"PRT": "Portugal", "DEU": "Germany"},
        count=2,
    )
    assert bundle.members["PRT"] == "Portugal"
    assert bundle.count == 2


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

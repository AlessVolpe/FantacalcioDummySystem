# SPDX-License-Identifier: AGPL-3.0-only

from dataclasses import replace
from decimal import Decimal, localcontext
from uuid import uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st

from fantacalciodummysystem.competitions.exceptions import InvalidCompetition
from fantacalciodummysystem.competitions.scoring_validation import (
    CRD_DEFAULT_RULES,
    MAX_U32,
    RuleConfiguration,
    ScoreInput,
    ScoreStatus,
    decimal_to_tenths,
    finalized_prefix,
    normalize_scores,
    uint32,
    validate_rules,
    validate_score_capacity,
)


@given(st.integers(min_value=0, max_value=MAX_U32))
def test_exact_tenths_roundtrip(value: int) -> None:
    text = f"{value // 10}.{value % 10}"
    with localcontext() as context:
        context.prec = 1
        assert decimal_to_tenths(text) == value
        assert decimal_to_tenths(Decimal(text)) == value
        assert decimal_to_tenths(text + "00") == value


@pytest.mark.parametrize(
    "value",
    [
        "0.01",
        "66.55",
        "-1",
        "429496729.6",
        "NaN",
        "1e2",
        " 66.5",
        "１",
        "1" * 129,
        66.5,
        66,
        True,
        Decimal("NaN"),
        Decimal("Infinity"),
        Decimal("1e-1000000000"),
        Decimal("1e1000000000"),
    ],
)
def test_inexact_or_unsupported_points(value: object) -> None:
    with pytest.raises(InvalidCompetition):
        decimal_to_tenths(value)


@pytest.mark.parametrize("value", [True, -1, MAX_U32 + 1, 1.0, "1"])
def test_u32_type_and_bounds(value: object) -> None:
    with pytest.raises(InvalidCompetition):
        uint32(value, field="test")


def test_score_matrix_status_and_prefix() -> None:
    a, b = uuid4(), uuid4()
    scores = (
        ScoreInput(a, 4, 0, ScoreStatus.FINAL),
        ScoreInput(b, 4, 0, ScoreStatus.FINAL),
        ScoreInput(a, 6, 0, ScoreStatus.PENDING),
        ScoreInput(b, 6, 660, ScoreStatus.FINAL),
        ScoreInput(a, 9, 660, ScoreStatus.FINAL),
        ScoreInput(b, 9, 660, ScoreStatus.FINAL),
    )
    assert finalized_prefix([4, 6, 9], [a, b], scores) == 1
    assert normalize_scores(scores) == normalize_scores(tuple(reversed(scores)))
    with pytest.raises(InvalidCompetition):
        normalize_scores((scores[0], scores[0]))
    with pytest.raises(InvalidCompetition):
        normalize_scores((ScoreInput(a, 4, 1, ScoreStatus.PENDING),))


@pytest.mark.parametrize(
    "rules",
    [
        replace(CRD_DEFAULT_RULES, goal_thresholds_tenths=(660,)),
        replace(
            CRD_DEFAULT_RULES,
            goal_thresholds_tenths=(659, 700, 740, 780, 820, 860, 900, 940),
        ),
        replace(
            CRD_DEFAULT_RULES,
            goal_thresholds_tenths=(660, 660, 740, 780, 820, 860, 900, 940),
        ),
        replace(CRD_DEFAULT_RULES, post_eighth_step_tenths=0),
        replace(CRD_DEFAULT_RULES, home_advantage_enabled=True),
        replace(CRD_DEFAULT_RULES, limit_draw_min_gap_tenths=MAX_U32 + 1),
    ],
)
def test_invalid_rules(rules: RuleConfiguration) -> None:
    with pytest.raises(InvalidCompetition):
        validate_rules(rules)


def test_disabled_rule_parameters_preserved_and_zero_gaps_valid() -> None:
    rules = replace(
        CRD_DEFAULT_RULES,
        home_advantage_tenths=30,
        home_advantage_exclude_final_cycle=True,
        limit_victory_enabled=True,
        limit_draw_enabled=True,
    )
    assert validate_rules(rules) == rules


def test_capacity_bounds() -> None:
    team = uuid4()
    score = ScoreInput(team, 1, MAX_U32, ScoreStatus.FINAL)
    validate_score_capacity([score])
    with pytest.raises(InvalidCompetition):
        validate_score_capacity([score, ScoreInput(team, 2, 1, ScoreStatus.FINAL)])
    rules = replace(
        CRD_DEFAULT_RULES, home_advantage_enabled=True, home_advantage_tenths=1
    )
    with pytest.raises(InvalidCompetition):
        validate_score_capacity([score], rules)
    validate_score_capacity([replace(score, points_tenths=MAX_U32 - 1)], rules)

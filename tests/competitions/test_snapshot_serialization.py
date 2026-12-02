# SPDX-License-Identifier: AGPL-3.0-only

from dataclasses import replace
from uuid import UUID

import pytest
from hypothesis import given
from hypothesis import strategies as st

from fantacalciodummysystem.competitions.calendar_validation import (
    FixtureInput,
    RoundInput,
)
from fantacalciodummysystem.competitions.exceptions import InvalidCompetition
from fantacalciodummysystem.competitions.scoring_validation import (
    CRD_DEFAULT_PRESET,
    CRD_DEFAULT_RULES,
    RULE_FORMAT_VERSION,
    ScoreInput,
    ScoreStatus,
)
from fantacalciodummysystem.competitions.snapshot_serialization import (
    MAX_SNAPSHOT_BYTES,
    build_snapshot,
    canonical_bytes,
    snapshot_digest,
)
from fantacalciodummysystem.competitions.snapshot_validation import (
    NATIVE_REFERENCE_POLICY,
    POLICY_FORMAT_VERSION,
    PolicyCompatibility,
    PolicyOrigin,
    RankingCriterion,
    SportingPolicy,
    SportingPolicyInput,
    classify_policy,
    validate_policy,
    validate_stored_policy,
)
from fantacalciodummysystem.competitions.validators import CompetitionMetadata

EMPTY_LIST: list[object] = []

TEAMS = tuple((UUID(int=i), f"Squadra {i} è") for i in range(1, 5))
A, B, C, D = (team_id for team_id, _ in TEAMS)
ROUNDS = (
    RoundInput(1, 4, (FixtureInput(A, B), FixtureInput(C, D))),
    RoundInput(2, 6, (FixtureInput(B, C), FixtureInput(D, A))),
)
SCORES = tuple(
    ScoreInput(
        team_id,
        day,
        665 if day == 4 else 0,
        ScoreStatus.FINAL if day == 4 else ScoreStatus.PENDING,
    )
    for day in (4, 6)
    for team_id, _ in TEAMS
)


def _build(
    teams: tuple[tuple[UUID, str], ...] = TEAMS,
    rounds: tuple[RoundInput, ...] = ROUNDS,
    scores: tuple[ScoreInput, ...] = SCORES,
    policy: SportingPolicy | None = None,
) -> dict[str, object]:
    return build_snapshot(
        competition_id=UUID(int=99),
        metadata=CompetitionMetadata("League", 2026),
        teams=teams,
        rounds=rounds,
        scores=scores,
        rules=CRD_DEFAULT_RULES,
        rules_format_version=RULE_FORMAT_VERSION,
        preset=CRD_DEFAULT_PRESET,
        score_basis_confirmed=True,
        policy=policy,
    )


def test_canonical_golden_vector() -> None:
    value: dict[str, object] = {"z": "è", "a": [True, None, 0]}
    assert canonical_bytes(value) == '{"a":[true,null,0],"z":"è"}'.encode()
    assert (
        snapshot_digest(value)
        == (
            "6894715adcb275e92279142e3e4408c26732e7f0fee0266848dd2480ed6fe276"  # pragma: allowlist secret
        )
    )
    assert canonical_bytes(value) == canonical_bytes({"a": [True, None, 0], "z": "è"})


def test_full_snapshot_golden_digest() -> None:
    assert (
        snapshot_digest(_build())
        == (
            "44f3e7ad4113cd1f8910069c89e1ad9018db64c3058debb1a42b2aa9e98f4464"  # pragma: allowlist secret
        )
    )


@given(
    st.permutations(TEAMS),
    st.permutations(ROUNDS),
    st.permutations(SCORES),
    st.booleans(),
)
def test_canonical_projection_order(
    teams: list[tuple[UUID, str]],
    rounds: list[RoundInput],
    scores: list[ScoreInput],
    reverse_fixtures: bool,
) -> None:
    changed = tuple(
        replace(row, fixtures=tuple(reversed(row.fixtures)))
        if reverse_fixtures
        else row
        for row in rounds
    )
    assert canonical_bytes(
        _build(tuple(teams), changed, tuple(scores))
    ) == canonical_bytes(_build())


def test_content_changes_with_direction_status_and_policy() -> None:
    original = snapshot_digest(_build())
    flipped = replace(ROUNDS[0], fixtures=(FixtureInput(B, A), FixtureInput(C, D)))
    assert snapshot_digest(_build(rounds=(flipped, ROUNDS[1]))) != original
    final_zero = replace(SCORES[-1], status=ScoreStatus.FINAL)
    assert snapshot_digest(_build(scores=(*SCORES[:-1], final_zero))) != original
    assert (
        snapshot_digest(
            _build(
                policy=SportingPolicy(
                    1, PolicyOrigin.NATIVE_REFERENCE, NATIVE_REFERENCE_POLICY
                )
            )
        )
        != original
    )
    assert _build()["sporting_policy"] is None


@pytest.mark.parametrize(
    "value",
    [
        None,
        EMPTY_LIST,
        {1: "value"},
        {"a": 1.0},
        {"a": float("nan")},
        {"a": "\x00"},
        {"a": "\ud800"},
        {"a": 2**63},
        {"a": (1, 2)},
    ],
)
def test_reject_unsupported_json(value: object) -> None:
    with pytest.raises(InvalidCompetition):
        canonical_bytes(value)


def test_snapshot_bounds_and_incomplete_matrix() -> None:
    with pytest.raises(InvalidCompetition):
        canonical_bytes({"value": "a" * MAX_SNAPSHOT_BYTES})
    nested: object = None
    for _ in range(18):
        layer: list[object] = [nested]
        nested = layer
    with pytest.raises(InvalidCompetition):
        canonical_bytes({"value": nested})
    with pytest.raises(InvalidCompetition):
        _build(scores=SCORES[:-1])


def test_policy_compatibility_and_order() -> None:
    assert classify_policy(None) == PolicyCompatibility.UNKNOWN
    reference = SportingPolicy(
        POLICY_FORMAT_VERSION, PolicyOrigin.NATIVE_REFERENCE, NATIVE_REFERENCE_POLICY
    )
    declared = replace(reference, origin=PolicyOrigin.DECLARED)
    assert (
        classify_policy(reference)
        == classify_policy(declared)
        == PolicyCompatibility.REFERENCE_COMPATIBLE
    )
    extended = replace(
        NATIVE_REFERENCE_POLICY, ranking_criteria=tuple(RankingCriterion)
    )
    assert validate_policy(extended) == extended
    assert (
        classify_policy(replace(declared, configuration=extended))
        == PolicyCompatibility.UNSUPPORTED
    )
    assert (
        classify_policy(
            replace(
                declared, configuration=replace(NATIVE_REFERENCE_POLICY, win_points=2)
            )
        )
        == PolicyCompatibility.UNSUPPORTED
    )
    with pytest.raises(InvalidCompetition):
        validate_stored_policy(replace(reference, configuration=extended))


@pytest.mark.parametrize(
    "configuration",
    [
        replace(NATIVE_REFERENCE_POLICY, win_points=-1),
        replace(NATIVE_REFERENCE_POLICY, draw_points=2**32),
        replace(NATIVE_REFERENCE_POLICY, ranking_criteria=()),
        replace(
            NATIVE_REFERENCE_POLICY, ranking_criteria=(RankingCriterion.FANTASY_TOTAL,)
        ),
        replace(
            NATIVE_REFERENCE_POLICY,
            ranking_criteria=(RankingCriterion.CHAMPIONSHIP_POINTS,) * 2,
        ),
    ],
)
def test_invalid_policy(configuration: SportingPolicyInput) -> None:
    with pytest.raises(InvalidCompetition):
        validate_policy(configuration)


def test_maximum_application_matrix_fits_snapshot_limit() -> None:
    teams = tuple((UUID(int=i), "è" * 127 + "x") for i in range(1, 21))
    pairs = tuple(
        FixtureInput(a[0], b[0]) for a, b in zip(teams[::2], teams[1::2], strict=True)
    )
    rounds = tuple(RoundInput(i, i, pairs) for i in range(1, 39))
    scores = tuple(
        ScoreInput(team, day, 0, ScoreStatus.PENDING)
        for day in range(1, 39)
        for team, _ in teams
    )
    snapshot = build_snapshot(
        competition_id=UUID(int=99),
        metadata=CompetitionMetadata("è" * 150, 2026, "𐀀" * 2000),
        teams=teams,
        rounds=rounds,
        scores=scores,
        rules=CRD_DEFAULT_RULES,
        rules_format_version=RULE_FORMAT_VERSION,
        preset=CRD_DEFAULT_PRESET,
        score_basis_confirmed=True,
        policy=None,
    )
    assert len(scores) == 760
    assert len(canonical_bytes(snapshot)) < MAX_SNAPSHOT_BYTES

# SPDX-License-Identifier: AGPL-3.0-only

"""Versioned sporting-policy semantics; no ranking or match resolution."""

from dataclasses import dataclass
from enum import StrEnum

from .exceptions import InvalidCompetition
from .scoring_validation import uint32

SNAPSHOT_FORMAT_VERSION = 1
POLICY_FORMAT_VERSION = 1
PROVENANCE_FORMAT_VERSION = 1
NATIVE_REFERENCE_RELEASE = "3.1.4"
NATIVE_REFERENCE_WIRE = "1.0"


class RankingCriterion(StrEnum):
    CHAMPIONSHIP_POINTS = "championship_points"
    FANTASY_TOTAL = "fantasy_total"
    GOAL_DIFFERENCE = "goal_difference"
    GOALS_FOR = "goals_for"
    GOALS_AGAINST = "goals_against"
    HEAD_TO_HEAD = "head_to_head"


class PolicyOrigin(StrEnum):
    DECLARED = "declared"
    NATIVE_REFERENCE = "native_reference"


class PolicyCompatibility(StrEnum):
    UNKNOWN = "unknown_policy"
    REFERENCE_COMPATIBLE = "reference_compatible"
    UNSUPPORTED = "unsupported_policy"


@dataclass(frozen=True, slots=True)
class SportingPolicyInput:
    win_points: int
    draw_points: int
    loss_points: int
    ranking_criteria: tuple[RankingCriterion, ...]


@dataclass(frozen=True, slots=True)
class SportingPolicy:
    format_version: int
    origin: PolicyOrigin
    configuration: SportingPolicyInput


NATIVE_REFERENCE_POLICY = SportingPolicyInput(
    3,
    1,
    0,
    (
        RankingCriterion.CHAMPIONSHIP_POINTS,
        RankingCriterion.FANTASY_TOTAL,
        RankingCriterion.GOAL_DIFFERENCE,
    ),
)


def validate_policy(configuration: SportingPolicyInput) -> SportingPolicyInput:
    win = uint32(configuration.win_points, field="win_points")
    draw = uint32(configuration.draw_points, field="draw_points")
    loss = uint32(configuration.loss_points, field="loss_points")
    try:
        criteria = tuple(
            RankingCriterion(value) for value in configuration.ranking_criteria
        )
    except (ValueError, TypeError) as exc:
        raise InvalidCompetition("Unknown sporting ranking criterion") from exc
    if (
        not 1 <= len(criteria) <= len(RankingCriterion)
        or len(set(criteria)) != len(criteria)
        or RankingCriterion.CHAMPIONSHIP_POINTS not in criteria
    ):
        raise InvalidCompetition("Ranking criteria must be unique and include points")
    return SportingPolicyInput(win, draw, loss, criteria)


def validate_stored_policy(policy: SportingPolicy) -> SportingPolicy:
    if policy.format_version != POLICY_FORMAT_VERSION:
        raise InvalidCompetition("Unsupported sporting policy format")
    try:
        origin = PolicyOrigin(policy.origin)
    except ValueError as exc:
        raise InvalidCompetition("Unknown sporting policy origin") from exc
    configuration = validate_policy(policy.configuration)
    if (
        origin == PolicyOrigin.NATIVE_REFERENCE
        and configuration != NATIVE_REFERENCE_POLICY
    ):
        raise InvalidCompetition("Native reference policy does not match its version")
    return SportingPolicy(POLICY_FORMAT_VERSION, origin, configuration)


def classify_policy(policy: SportingPolicy | None) -> PolicyCompatibility:
    """Static comparison only; never attest native validation or readiness."""
    if policy is None:
        return PolicyCompatibility.UNKNOWN
    clean = validate_stored_policy(policy)
    if clean.configuration == NATIVE_REFERENCE_POLICY:
        return PolicyCompatibility.REFERENCE_COMPATIBLE
    return PolicyCompatibility.UNSUPPORTED

# SPDX-License-Identifier: AGPL-3.0-only

"""Pure score and rule input validation against CRD v3.1.4."""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from django.db.models import TextChoices

from .calendar_validation import MAX_MATCHDAYS, MAX_TEAMS
from .exceptions import InvalidCompetition

MAX_U32 = 2**32 - 1
MAX_SCORE_CELLS = MAX_MATCHDAYS * MAX_TEAMS
RULE_FORMAT_VERSION = 1
CRD_DEFAULT_PRESET = "crd-default-v3.1.4"


class ScoreStatus(TextChoices):
    FINAL = "FINAL", "Final"
    PENDING = "PENDING", "Pending"


@dataclass(frozen=True, slots=True)
class ScoreInput:
    team_id: UUID
    serie_a_matchday: int
    points_tenths: int
    status: ScoreStatus


@dataclass(frozen=True, slots=True)
class RuleConfiguration:
    goal_thresholds_tenths: tuple[int, ...]
    post_eighth_step_tenths: int
    limit_victory_enabled: bool
    limit_victory_max_gap_tenths: int
    limit_victory_include_subthreshold: bool
    limit_draw_enabled: bool
    limit_draw_min_gap_tenths: int
    limit_draw_include_subthreshold: bool
    home_advantage_enabled: bool
    home_advantage_tenths: int
    home_advantage_exclude_final_cycle: bool


CRD_DEFAULT_RULES = RuleConfiguration(
    (660, 700, 740, 780, 820, 860, 900, 940),
    40,
    False,
    0,
    False,
    False,
    0,
    False,
    False,
    0,
    False,
)


def uint32(value: object, *, field: str) -> int:
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 0 <= value <= MAX_U32
    ):
        raise InvalidCompetition(f"{field} must be an unsigned 32-bit integer")
    return value


def decimal_to_tenths(value: object) -> int:
    """Convert exact points, without depending on the active Decimal context."""
    if isinstance(value, str):
        if len(value) > 128 or re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value) is None:
            raise InvalidCompetition("Expected nonnegative decimal score text")
        value = Decimal(value)
    if not isinstance(value, Decimal) or not value.is_finite() or value < 0:
        raise InvalidCompetition("Expected a finite nonnegative Decimal score")
    if value.is_zero():
        return 0
    _, digits, exponent = value.as_tuple()
    if not isinstance(exponent, int):
        raise InvalidCompetition("Invalid decimal exponent")
    end = len(digits)
    while digits[end - 1] == 0:
        end -= 1
        exponent += 1
    power = exponent + 1
    if power < 0 or end + power > 10:
        raise InvalidCompetition("Score exceeds exact tenths precision or range")
    result = 0
    for digit in digits[:end]:
        result = result * 10 + digit
    return uint32(result * 10**power, field="points_tenths")


def normalize_scores(values: Sequence[ScoreInput]) -> tuple[ScoreInput, ...]:
    if not 1 <= len(values) <= MAX_SCORE_CELLS:
        raise InvalidCompetition("Invalid score batch size")
    seen: set[tuple[UUID, int]] = set()
    result: list[ScoreInput] = []
    for value in values:
        if not isinstance(value.team_id, UUID):
            raise InvalidCompetition("Score team identity must be a UUID")
        day = uint32(value.serie_a_matchday, field="serie_a_matchday")
        if not 1 <= day <= MAX_MATCHDAYS:
            raise InvalidCompetition("Invalid score matchday")
        points = uint32(value.points_tenths, field="points_tenths")
        try:
            status = ScoreStatus(value.status)
        except ValueError as exc:
            raise InvalidCompetition("Invalid score status") from exc
        if status == ScoreStatus.PENDING and points != 0:
            raise InvalidCompetition("Pending score must be zero")
        key = (value.team_id, day)
        if key in seen:
            raise InvalidCompetition("Duplicate score observation")
        seen.add(key)
        result.append(ScoreInput(value.team_id, day, points, status))
    return tuple(sorted(result, key=lambda item: (item.serie_a_matchday, item.team_id)))


def _validate_flag(value: object) -> None:
    if not isinstance(value, bool):
        raise InvalidCompetition("Rule flags must be booleans")


def validate_rules(rules: RuleConfiguration) -> RuleConfiguration:
    thresholds = tuple(
        uint32(value, field="goal threshold") for value in rules.goal_thresholds_tenths
    )
    if (
        len(thresholds) != 8
        or thresholds[0] != 660
        or any(a >= b for a, b in zip(thresholds, thresholds[1:], strict=False))
    ):
        raise InvalidCompetition("Eight increasing thresholds starting at 660 required")
    step = uint32(rules.post_eighth_step_tenths, field="post_eighth_step_tenths")
    victory_gap = uint32(rules.limit_victory_max_gap_tenths, field="victory gap")
    draw_gap = uint32(rules.limit_draw_min_gap_tenths, field="draw gap")
    bonus = uint32(rules.home_advantage_tenths, field="home advantage")
    for flag in (
        rules.limit_victory_enabled,
        rules.limit_victory_include_subthreshold,
        rules.limit_draw_enabled,
        rules.limit_draw_include_subthreshold,
        rules.home_advantage_enabled,
        rules.home_advantage_exclude_final_cycle,
    ):
        _validate_flag(flag)
    if not step or (rules.home_advantage_enabled and not bonus):
        raise InvalidCompetition("Positive step and enabled home advantage required")
    return RuleConfiguration(
        thresholds,
        step,
        rules.limit_victory_enabled,
        victory_gap,
        rules.limit_victory_include_subthreshold,
        rules.limit_draw_enabled,
        draw_gap,
        rules.limit_draw_include_subthreshold,
        rules.home_advantage_enabled,
        bonus,
        rules.home_advantage_exclude_final_cycle,
    )


def validate_score_capacity(
    scores: Iterable[ScoreInput], rules: RuleConfiguration | None = None
) -> None:
    """Native cumulative totals and any possible home assignment must fit u32."""
    totals: dict[UUID, int] = {}
    bonus = rules.home_advantage_tenths if rules and rules.home_advantage_enabled else 0
    for item in scores:
        if item.status == ScoreStatus.FINAL:
            total = totals.get(item.team_id, 0) + item.points_tenths
            if total > MAX_U32 or item.points_tenths > MAX_U32 - bonus:
                raise InvalidCompetition(
                    "Score totals or potential home bonus overflow"
                )
            totals[item.team_id] = total


def finalized_prefix(
    days: Sequence[int], teams: Sequence[UUID], scores: Sequence[ScoreInput]
) -> int:
    final = {
        (item.team_id, item.serie_a_matchday)
        for item in scores
        if item.status == ScoreStatus.FINAL
    }
    prefix = 0
    for day in days:
        if not teams or any((team, day) not in final for team in teams):
            break
        prefix += 1
    return prefix

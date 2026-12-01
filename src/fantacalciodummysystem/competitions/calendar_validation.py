# SPDX-License-Identifier: AGPL-3.0-only

"""Pure input normalization for the original historical calendar."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from uuid import UUID

from .exceptions import InvalidCompetition
from .validators import MAX_SEASON_START_YEAR, MIN_SEASON_START_YEAR, normalize_text

MIN_TEAMS = 2
MAX_TEAMS = 20
MAX_TEAM_NAME_BYTES = 255
MAX_MATCHDAYS = 38
EARLY_MATCHDAYS = 34
EXPANSION_SEASON_START_YEAR = 2004


@dataclass(frozen=True, slots=True, order=True)
class FixtureInput:
    home_team_id: UUID
    away_team_id: UUID


@dataclass(frozen=True, slots=True)
class RoundInput:
    league_ordinal: int
    serie_a_matchday: int
    fixtures: tuple[FixtureInput, ...]


def max_matchdays(season_start_year: object) -> int:
    """Regular Serie A matchdays, not CRD's generic transport limit."""
    if (
        not isinstance(season_start_year, int)
        or isinstance(season_start_year, bool)
        or not MIN_SEASON_START_YEAR <= season_start_year <= MAX_SEASON_START_YEAR
    ):
        raise InvalidCompetition("Unsupported season")
    return (
        EARLY_MATCHDAYS
        if season_start_year < EXPANSION_SEASON_START_YEAR
        else MAX_MATCHDAYS
    )


def normalize_team_name(value: object) -> str:
    name = normalize_text(
        value, field="team name", maximum=MAX_TEAM_NAME_BYTES, required=True
    )
    if len(name.encode("utf-8")) > MAX_TEAM_NAME_BYTES:
        raise InvalidCompetition("Team name exceeds the UTF-8 byte limit")
    return name


def _bounded_integer(value: object, maximum: int, field: str) -> int:
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 1 <= value <= maximum
    ):
        raise InvalidCompetition(f"{field} is outside the supported range")
    return value


def validate_calendar(
    *,
    team_ids: Collection[UUID],
    rounds: Sequence[RoundInput],
    season_start_year: int,
) -> tuple[RoundInput, ...]:
    """Validate complete participation and return canonical ordering.

    No native generator feasibility checks. Round order follows explicit league
    ordinals; fixture list order is immaterial, but direction is significant.
    """
    count = len(team_ids)
    if not MIN_TEAMS <= count <= MAX_TEAMS or count % 2:
        raise InvalidCompetition("A calendar requires an even roster of 2–20 teams")
    if any(not isinstance(team_id, UUID) for team_id in team_ids):
        raise InvalidCompetition("Team identity must be a UUID")
    roster = set(team_ids)
    if len(roster) != count:
        raise InvalidCompetition("Duplicate team identity")
    maximum = max_matchdays(season_start_year)
    if not 1 <= len(rounds) <= maximum:
        raise InvalidCompetition("Invalid number of rounds for the season")
    by_ordinal: dict[int, RoundInput] = {}
    for round_input in rounds:
        ordinal = _bounded_integer(
            round_input.league_ordinal, maximum, "League ordinal"
        )
        matchday = _bounded_integer(
            round_input.serie_a_matchday, maximum, "Serie A matchday"
        )
        if ordinal in by_ordinal:
            raise InvalidCompetition("Duplicate league ordinal")
        if len(round_input.fixtures) != count // 2:
            raise InvalidCompetition("Round has an invalid number of fixtures")
        seen: set[UUID] = set()
        for fixture in round_input.fixtures:
            for team_id in (fixture.home_team_id, fixture.away_team_id):
                if not isinstance(team_id, UUID) or team_id not in roster:
                    raise InvalidCompetition("Fixture references an unknown team")
                if team_id in seen:
                    raise InvalidCompetition("A team appears more than once in a round")
                seen.add(team_id)
        if seen != roster:
            raise InvalidCompetition("Incomplete round participation")
        by_ordinal[ordinal] = RoundInput(
            ordinal, matchday, tuple(sorted(round_input.fixtures))
        )
    if set(by_ordinal) != set(range(1, len(rounds) + 1)):
        raise InvalidCompetition("League ordinals must be contiguous from one")
    canonical = tuple(by_ordinal[ordinal] for ordinal in sorted(by_ordinal))
    previous_day = 0
    for round_input in canonical:
        if round_input.serie_a_matchday <= previous_day:
            raise InvalidCompetition("Serie A matchdays must strictly increase")
        previous_day = round_input.serie_a_matchday
    return canonical

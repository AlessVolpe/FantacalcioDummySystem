# SPDX-License-Identifier: AGPL-3.0-only

from dataclasses import replace
from uuid import UUID

import pytest
from hypothesis import given
from hypothesis import strategies as st

from fantacalciodummysystem.competitions.calendar_validation import (
    FixtureInput,
    RoundInput,
    max_matchdays,
    normalize_team_name,
    validate_calendar,
)
from fantacalciodummysystem.competitions.exceptions import InvalidCompetition

TEAMS = tuple(UUID(int=i) for i in range(1, 5))
PAIRS = (FixtureInput(TEAMS[0], TEAMS[1]), FixtureInput(TEAMS[2], TEAMS[3]))


@pytest.mark.parametrize(
    ("season", "maximum"), [(1988, 34), (2003, 34), (2004, 38), (2026, 38)]
)
def test_season_bounds(season: int, maximum: int) -> None:
    assert max_matchdays(season) == maximum
    full = tuple(RoundInput(i, i, PAIRS) for i in range(1, maximum + 1))
    assert (
        validate_calendar(team_ids=TEAMS, rounds=full, season_start_year=season) == full
    )
    with pytest.raises(InvalidCompetition):
        validate_calendar(
            team_ids=TEAMS,
            rounds=(*full, RoundInput(maximum + 1, maximum + 1, PAIRS)),
            season_start_year=season,
        )
    with pytest.raises(InvalidCompetition):
        validate_calendar(
            team_ids=TEAMS,
            rounds=(RoundInput(1, maximum + 1, PAIRS),),
            season_start_year=season,
        )


@pytest.mark.parametrize("value", [1987, 9999, True])
def test_unsupported_season(value: int) -> None:
    with pytest.raises(InvalidCompetition):
        max_matchdays(value)


@pytest.mark.parametrize("name", ["", "   ", "x\x00", "\ud800", "é" * 128, True])
def test_invalid_team_name(name: object) -> None:
    with pytest.raises(InvalidCompetition):
        normalize_team_name(name)


def test_name_utf8_bound_and_trim() -> None:
    name = "é" * 127 + "x"
    assert len(name.encode("utf-8")) == 255
    assert normalize_team_name(f" {name} ") == name
    assert normalize_team_name("  MiXeD Name  ") == "MiXeD Name"


@pytest.mark.parametrize("count", [0, 1, 3, 21, 22])
def test_ineligible_roster(count: int) -> None:
    with pytest.raises(InvalidCompetition):
        validate_calendar(
            team_ids=tuple(UUID(int=i) for i in range(count)),
            rounds=(RoundInput(1, 1, PAIRS),),
            season_start_year=2026,
        )


@pytest.mark.parametrize(
    "rounds",
    [
        (),
        (RoundInput(2, 1, PAIRS),),
        (RoundInput(1, 1, PAIRS), RoundInput(1, 2, PAIRS)),
        (RoundInput(1, 3, PAIRS), RoundInput(2, 3, PAIRS)),
        (RoundInput(1, 3, PAIRS), RoundInput(2, 2, PAIRS)),
        (RoundInput(True, 1, PAIRS),),
        (RoundInput(1, True, PAIRS),),
        (RoundInput(1, 0, PAIRS),),
        (RoundInput(1, 1, PAIRS[:1]),),
        (RoundInput(1, 1, (PAIRS[0], PAIRS[0])),),
        (RoundInput(1, 1, (PAIRS[0], FixtureInput(TEAMS[2], TEAMS[0]))),),
        (RoundInput(1, 1, (FixtureInput(TEAMS[0], TEAMS[0]), PAIRS[1])),),
        (RoundInput(1, 1, (PAIRS[0], FixtureInput(TEAMS[2], UUID(int=99)))),),
    ],
)
def test_invalid_calendars(rounds: tuple[RoundInput, ...]) -> None:
    with pytest.raises(InvalidCompetition):
        validate_calendar(team_ids=TEAMS, rounds=rounds, season_start_year=2026)


def test_duplicate_roster_identity() -> None:
    with pytest.raises(InvalidCompetition):
        validate_calendar(
            team_ids=(TEAMS[0], TEAMS[0], TEAMS[2], TEAMS[3]),
            rounds=(RoundInput(1, 1, PAIRS),),
            season_start_year=2026,
        )


@given(st.integers(min_value=1, max_value=10), st.integers(min_value=1, max_value=38))
def test_equivalent_input_order_and_direction(team_pairs: int, day: int) -> None:
    teams = tuple(UUID(int=i) for i in range(1, 2 * team_pairs + 1))
    fixtures = tuple(
        FixtureInput(a, b) for a, b in zip(teams[::2], teams[1::2], strict=True)
    )
    original = RoundInput(1, day, fixtures)
    reordered = replace(original, fixtures=tuple(reversed(fixtures)))
    # Explicit keywords keep the contract statically typed.
    assert validate_calendar(
        team_ids=teams, rounds=(reordered,), season_start_year=2026
    ) == (original,)
    changed = replace(
        original,
        fixtures=tuple(FixtureInput(f.away_team_id, f.home_team_id) for f in fixtures),
    )
    assert validate_calendar(
        team_ids=teams, rounds=(changed,), season_start_year=2026
    ) != (original,)


def test_synthetic_provider_dimensions() -> None:
    teams = tuple(UUID(int=i) for i in range(1, 11))
    rounds: list[RoundInput] = []
    for ordinal in range(1, 36):
        offset = (ordinal - 1) % len(teams)
        rotated = teams[offset:] + teams[:offset]
        pairs = tuple(
            FixtureInput(a, b) for a, b in zip(rotated[::2], rotated[1::2], strict=True)
        )
        rounds.append(RoundInput(ordinal, ordinal + 3, pairs))
    canonical = validate_calendar(team_ids=teams, rounds=rounds, season_start_year=2026)
    assert len(canonical) == 35
    assert canonical[0].serie_a_matchday == 4
    assert canonical[-1].serie_a_matchday == 38
    assert sum(len(item.fixtures) for item in canonical) == 175
    assert (
        validate_calendar(
            team_ids=teams, rounds=tuple(reversed(canonical)), season_start_year=2026
        )
        == canonical
    )

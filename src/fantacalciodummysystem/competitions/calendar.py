# SPDX-License-Identifier: AGPL-3.0-only

"""Original calendar reads and atomic, identity-preserving reconciliation."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from django.db import transaction

from .calendar_validation import FixtureInput, RoundInput, validate_calendar
from .exceptions import CompetitionConflict
from .models import Competition, Fixture, Round, Score, Team
from .scores import _initialize_pending
from .scoring_validation import ScoreStatus
from .services import (
    _advance_source,
    _lock_owned_competition,
    _locked_competition,
    _require_draft,
    _require_editable,
)


@dataclass(frozen=True, slots=True)
class StoredFixture:
    id: int
    home_team_id: UUID
    away_team_id: UUID


@dataclass(frozen=True, slots=True)
class StoredRound:
    id: int
    league_ordinal: int
    serie_a_matchday: int
    fixtures: tuple[StoredFixture, ...]


@dataclass(frozen=True, slots=True)
class CalendarSnapshot:
    source_version: int
    rounds: tuple[StoredRound, ...]


def _load_calendar(competition: Competition) -> CalendarSnapshot:
    """Caller holds the aggregate lock, including for multi-query reads."""
    fixtures: defaultdict[int, list[StoredFixture]] = defaultdict(list)
    for fixture in Fixture.objects.filter(competition=competition):
        fixtures[fixture.round_id].append(
            StoredFixture(fixture.id, fixture.home_team_id, fixture.away_team_id)
        )
    return CalendarSnapshot(
        source_version=competition.source_version,
        rounds=tuple(
            StoredRound(
                round_record.id,
                round_record.league_ordinal,
                round_record.serie_a_matchday,
                tuple(fixtures[round_record.id]),
            )
            for round_record in Round.objects.filter(competition=competition)
        ),
    )


@transaction.atomic
def get_original_calendar(*, actor_id: UUID, competition_id: UUID) -> CalendarSnapshot:
    # Both queries and the returned source version describe one committed
    # aggregate state. The same lock order is used by every writer.
    competition = _lock_owned_competition(
        actor_id=actor_id, competition_id=competition_id
    )
    return _load_calendar(competition)


def _as_inputs(snapshot: CalendarSnapshot) -> tuple[RoundInput, ...]:
    return tuple(
        RoundInput(
            round_record.league_ordinal,
            round_record.serie_a_matchday,
            tuple(
                FixtureInput(fixture.home_team_id, fixture.away_team_id)
                for fixture in round_record.fixtures
            ),
        )
        for round_record in snapshot.rounds
    )


def _reconcile_rounds(
    competition: Competition, rounds: tuple[RoundInput, ...]
) -> dict[int, Round]:
    existing = {
        item.league_ordinal: item
        for item in Round.objects.filter(competition=competition)
    }
    desired = {item.league_ordinal: item.serie_a_matchday for item in rounds}
    for ordinal in existing.keys() - desired.keys():
        existing[ordinal].delete()
        del existing[ordinal]

    # Both sequences are strictly increasing. Move decreasing matchdays in
    # ascending ordinal order, then increasing ones in descending order. This
    # preserves round IDs without temporarily violating immediate uniqueness.
    for ordinal in sorted(existing):
        item = existing[ordinal]
        if desired[ordinal] < item.serie_a_matchday:
            item.serie_a_matchday = desired[ordinal]
            item.save(update_fields=["serie_a_matchday"])
    for ordinal in sorted(existing, reverse=True):
        item = existing[ordinal]
        if desired[ordinal] > item.serie_a_matchday:
            item.serie_a_matchday = desired[ordinal]
            item.save(update_fields=["serie_a_matchday"])
    for ordinal in sorted(desired.keys() - existing.keys()):
        existing[ordinal] = Round.objects.create(
            competition=competition,
            league_ordinal=ordinal,
            serie_a_matchday=desired[ordinal],
        )
    return existing


def _reconcile_fixtures(
    competition: Competition, round_record: Round, fixtures: tuple[FixtureInput, ...]
) -> None:
    existing = {
        FixtureInput(item.home_team_id, item.away_team_id): item.id
        for item in Fixture.objects.filter(competition=competition, round=round_record)
    }
    desired = set(fixtures)
    removed_ids = [existing[pair] for pair in existing.keys() - desired]
    if removed_ids:
        Fixture.objects.filter(competition=competition, pk__in=removed_ids).delete()
    # Delete displaced participants before inserting the new pairs. Unchanged
    # directed fixtures retain their database identities.
    Fixture.objects.bulk_create(
        [
            Fixture(
                competition=competition,
                round=round_record,
                home_team_id=pair.home_team_id,
                away_team_id=pair.away_team_id,
            )
            for pair in sorted(desired - existing.keys())
        ]
    )


@transaction.atomic
def replace_original_calendar(
    *,
    actor_id: UUID,
    competition_id: UUID,
    expected_source_version: int,
    rounds: Sequence[RoundInput],
) -> CalendarSnapshot:
    competition = _locked_competition(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
    )
    _require_editable(competition)
    canonical = validate_calendar(
        team_ids=list(
            Team.objects.filter(competition=competition).values_list("id", flat=True)
        ),
        rounds=rounds,
        season_start_year=competition.season_start_year,
    )
    previous = _load_calendar(competition)
    if canonical == _as_inputs(previous):
        return previous
    desired = {item.league_ordinal: item.serie_a_matchday for item in canonical}
    for ordinal, matchday in Score.objects.filter(
        competition=competition, status=ScoreStatus.FINAL
    ).values_list("round__league_ordinal", "round__serie_a_matchday"):
        if desired.get(ordinal) != matchday:
            raise CompetitionConflict("Cannot remove or remap a finalized observation")
    records = _reconcile_rounds(competition, canonical)
    for item in canonical:
        _reconcile_fixtures(competition, records[item.league_ordinal], item.fixtures)
    _initialize_pending(competition)
    _advance_source(competition)
    return _load_calendar(competition)


@transaction.atomic
def clear_original_calendar(
    *, actor_id: UUID, competition_id: UUID, expected_source_version: int
) -> CalendarSnapshot:
    competition = _locked_competition(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
    )
    _require_draft(competition)
    rounds = Round.objects.filter(competition=competition)
    if rounds.exists():
        if Score.objects.filter(
            competition=competition, status=ScoreStatus.FINAL
        ).exists():
            raise CompetitionConflict("Cannot clear a calendar with finalized scores")
        rounds.delete()
        _advance_source(competition)
    return CalendarSnapshot(competition.source_version, ())

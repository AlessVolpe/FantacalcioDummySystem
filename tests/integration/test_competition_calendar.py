# SPDX-License-Identifier: AGPL-3.0-only

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from typing import NoReturn
from uuid import uuid4

import pytest
from django.db import IntegrityError, connection, connections, transaction
from django.utils import timezone

from fantacalciodummysystem.accounts.models import User
from fantacalciodummysystem.competitions.calendar import (
    CalendarSnapshot,
    clear_original_calendar,
    get_original_calendar,
    replace_original_calendar,
)
from fantacalciodummysystem.competitions.calendar_validation import (
    FixtureInput,
    RoundInput,
)
from fantacalciodummysystem.competitions.exceptions import (
    CompetitionAccessDenied,
    CompetitionConflict,
    CompetitionNotFound,
    InvalidCompetition,
    StaleSourceVersion,
)
from fantacalciodummysystem.competitions.models import (
    Competition,
    Fixture,
    FixtureParticipation,
    Round,
    Team,
)
from fantacalciodummysystem.competitions.roster import (
    create_team,
    delete_team,
    get_team,
    list_teams,
    rename_team,
)
from fantacalciodummysystem.competitions.services import (
    archive_competition,
    create_competition,
    delete_draft,
    update_competition,
)
from fantacalciodummysystem.competitions.validators import CompetitionMetadata

pytestmark = [pytest.mark.integration, pytest.mark.django_db]


def _league(season: int = 2026) -> Competition:
    owner = User.objects.create_user(
        f"{uuid4().hex}@example.com",
        display_name="Researcher",
        email_verified_at=timezone.now(),
    )
    return create_competition(
        actor_id=owner.id, metadata=CompetitionMetadata("League", season)
    )


def _roster(competition: Competition, count: int = 4) -> list[Team]:
    teams: list[Team] = []
    for i in range(count):
        competition.refresh_from_db()
        teams.append(
            create_team(
                actor_id=competition.owner_id,
                competition_id=competition.id,
                expected_source_version=competition.source_version,
                name=f"Team {i + 1}",
            )
        )
    competition.refresh_from_db()
    return teams


def _pairs(teams: list[Team]) -> tuple[FixtureInput, ...]:
    return tuple(
        FixtureInput(a.id, b.id) for a, b in zip(teams[::2], teams[1::2], strict=True)
    )


def _replace(
    competition: Competition, rounds: tuple[RoundInput, ...]
) -> CalendarSnapshot:
    result = replace_original_calendar(
        actor_id=competition.owner_id,
        competition_id=competition.id,
        expected_source_version=competition.source_version,
        rounds=rounds,
    )
    competition.refresh_from_db()
    return result


def _read(competition: Competition) -> CalendarSnapshot:
    return get_original_calendar(
        actor_id=competition.owner_id, competition_id=competition.id
    )


def _clear(competition: Competition) -> CalendarSnapshot:
    result = clear_original_calendar(
        actor_id=competition.owner_id,
        competition_id=competition.id,
        expected_source_version=competition.source_version,
    )
    competition.refresh_from_db()
    return result


def test_roster_identity_noop_and_odd_draft() -> None:
    competition = _league()
    teams = _roster(competition, 3)
    assert competition.source_version == 4
    assert len({team.id for team in teams}) == 3
    assert all(team.id.version == 4 for team in teams)
    before = competition.updated_at
    updated_at = teams[0].updated_at
    unchanged = rename_team(
        actor_id=competition.owner_id,
        competition_id=competition.id,
        expected_source_version=4,
        team_id=teams[0].id,
        name=" Team 1 ",
    )
    assert unchanged.updated_at == updated_at
    competition.refresh_from_db()
    assert competition.source_version == 4 and competition.updated_at == before
    renamed = rename_team(
        actor_id=competition.owner_id,
        competition_id=competition.id,
        expected_source_version=4,
        team_id=teams[0].id,
        name="Team 2",
    )
    assert renamed.id == teams[0].id  # duplicate display names are allowed
    competition.refresh_from_db()
    assert competition.source_version == 5
    assert (
        list_teams(actor_id=competition.owner_id, competition_id=competition.id).count()
        == 3
    )
    assert (
        get_team(
            actor_id=competition.owner_id,
            competition_id=competition.id,
            team_id=renamed.id,
        ).name
        == "Team 2"
    )
    with pytest.raises(InvalidCompetition):
        _replace(
            competition, (RoundInput(1, 1, (FixtureInput(teams[0].id, teams[1].id),)),)
        )
    delete_team(
        actor_id=competition.owner_id,
        competition_id=competition.id,
        expected_source_version=5,
        team_id=teams[2].id,
    )
    competition.refresh_from_db()
    assert competition.source_version == 6
    assert Team.objects.filter(competition=competition).count() == 2


def test_roster_cap() -> None:
    competition = _league()
    _roster(competition, 20)
    with pytest.raises(CompetitionConflict):
        create_team(
            actor_id=competition.owner_id,
            competition_id=competition.id,
            expected_source_version=21,
            name="Too many",
        )
    assert Team.objects.filter(competition=competition).count() == 20
    competition.refresh_from_db()
    assert competition.source_version == 21


def test_replacement_retains_ids_and_preserves_noops() -> None:
    competition = _league()
    teams = _roster(competition)
    pairs = _pairs(teams)
    rounds = (RoundInput(1, 4, pairs), RoundInput(2, 5, pairs))
    first = _replace(competition, rounds)
    assert first.source_version == 6
    assert FixtureParticipation.objects.count() == 8
    timestamp = competition.updated_at
    reordered = tuple(
        RoundInput(r.league_ordinal, r.serie_a_matchday, tuple(reversed(r.fixtures)))
        for r in reversed(rounds)
    )
    assert _replace(competition, reordered) == first
    assert competition.updated_at == timestamp
    # Shift upwards, then downwards without temporary duplicate mapped days.
    shifted = _replace(competition, (RoundInput(1, 5, pairs), RoundInput(2, 6, pairs)))
    assert [r.id for r in shifted.rounds] == [r.id for r in first.rounds]
    assert [r.fixtures for r in shifted.rounds] == [r.fixtures for r in first.rounds]
    reversed_pair = (
        FixtureInput(pairs[0].away_team_id, pairs[0].home_team_id),
        pairs[1],
    )
    changed = _replace(
        competition, (RoundInput(1, 4, reversed_pair), RoundInput(2, 5, pairs))
    )
    assert changed.source_version == 8
    assert changed.rounds[0].id == first.rounds[0].id
    assert changed.rounds[1] == first.rounds[1]
    original_ids = {f.id for f in first.rounds[0].fixtures}
    changed_ids = {f.id for f in changed.rounds[0].fixtures}
    assert len(original_ids & changed_ids) == 1
    assert _read(competition) == changed
    assert FixtureParticipation.objects.count() == 8
    shortened = _replace(competition, (RoundInput(1, 4, reversed_pair),))
    assert shortened.rounds == changed.rounds[:1]
    assert FixtureParticipation.objects.count() == 4
    cleared = _clear(competition)
    assert cleared.rounds == ()
    assert not Fixture.objects.exists() and not FixtureParticipation.objects.exists()
    assert _clear(competition) == cleared


def test_calendar_blocks_structural_roster_and_season_changes() -> None:
    competition = _league()
    teams = _roster(competition)
    snapshot = _replace(competition, (RoundInput(1, 1, _pairs(teams)),))
    with pytest.raises(CompetitionConflict):
        create_team(
            actor_id=competition.owner_id,
            competition_id=competition.id,
            expected_source_version=snapshot.source_version,
            name="New team",
        )
    with pytest.raises(CompetitionConflict):
        delete_team(
            actor_id=competition.owner_id,
            competition_id=competition.id,
            expected_source_version=snapshot.source_version,
            team_id=teams[0].id,
        )
    with pytest.raises(CompetitionConflict):
        update_competition(
            actor_id=competition.owner_id,
            competition_id=competition.id,
            expected_source_version=snapshot.source_version,
            metadata=CompetitionMetadata("League", 2025),
        )
    assert _read(competition) == snapshot
    renamed = rename_team(
        actor_id=competition.owner_id,
        competition_id=competition.id,
        expected_source_version=snapshot.source_version,
        team_id=teams[0].id,
        name="Renamed",
    )
    assert renamed.id == teams[0].id
    competition.refresh_from_db()
    assert _read(competition).rounds == snapshot.rounds
    _clear(competition)
    update_competition(
        actor_id=competition.owner_id,
        competition_id=competition.id,
        expected_source_version=competition.source_version,
        metadata=CompetitionMetadata("League", 2025),
    )
    competition.refresh_from_db()
    assert competition.season_start_year == 2025


def test_season_specific_validation_in_service() -> None:
    competition = _league(2003)
    teams = _roster(competition, 2)
    pairs = _pairs(teams)
    with pytest.raises(InvalidCompetition):
        _replace(competition, (RoundInput(1, 35, pairs),))
    assert not Round.objects.exists()
    assert (
        _replace(competition, (RoundInput(1, 34, pairs),)).rounds[0].serie_a_matchday
        == 34
    )


def test_private_nested_ids_and_archive() -> None:
    first, second = _league(), _league()
    a, b = _roster(first, 2), _roster(second, 2)
    actor = User.objects.get(pk=second.owner_id)
    actor.is_staff = actor.is_superuser = True
    actor.save(update_fields=["is_staff", "is_superuser"])
    with pytest.raises(CompetitionNotFound):
        list_teams(actor_id=actor.id, competition_id=first.id)
    with pytest.raises(CompetitionNotFound):
        get_team(actor_id=first.owner_id, competition_id=first.id, team_id=b[0].id)
    with pytest.raises(CompetitionNotFound):
        rename_team(
            actor_id=first.owner_id,
            competition_id=first.id,
            expected_source_version=first.source_version,
            team_id=b[0].id,
            name="Foreign",
        )
    with pytest.raises(CompetitionNotFound):
        get_original_calendar(actor_id=actor.id, competition_id=first.id)
    with pytest.raises(InvalidCompetition):
        _replace(first, (RoundInput(1, 1, (FixtureInput(a[0].id, b[0].id),)),))
    first_snapshot = _replace(first, (RoundInput(1, 1, _pairs(a)),))
    archived = archive_competition(
        actor_id=first.owner_id,
        competition_id=first.id,
        expected_source_version=first_snapshot.source_version,
    )
    assert _read(archived).rounds == first_snapshot.rounds
    with pytest.raises(CompetitionConflict):
        _clear(archived)
    with pytest.raises(CompetitionConflict):
        rename_team(
            actor_id=first.owner_id,
            competition_id=first.id,
            expected_source_version=archived.source_version,
            team_id=a[0].id,
            name="Archived",
        )
    actor.is_active = False
    actor.save(update_fields=["is_active"])
    with pytest.raises(CompetitionAccessDenied):
        _read(second)


def test_stale_write_and_rollback(monkeypatch: pytest.MonkeyPatch) -> None:
    competition = _league()
    teams = _roster(competition)
    pairs = _pairs(teams)
    original = _replace(competition, (RoundInput(1, 1, pairs),))
    with pytest.raises(StaleSourceVersion):
        clear_original_calendar(
            actor_id=competition.owner_id,
            competition_id=competition.id,
            expected_source_version=original.source_version - 1,
        )
    changed = (
        FixtureInput(teams[0].id, teams[2].id),
        FixtureInput(teams[1].id, teams[3].id),
    )

    def fail(*args: object, **kwargs: object) -> NoReturn:
        raise RuntimeError("Injected fixture write failure")

    monkeypatch.setattr(Fixture.objects, "bulk_create", fail)
    with pytest.raises(RuntimeError, match="Injected fixture write failure"):
        _replace(competition, (RoundInput(1, 2, changed),))
    assert _read(competition) == original
    assert FixtureParticipation.objects.count() == 4


def test_database_constraints_and_derived_rows() -> None:
    competition, other = _league(), _league()
    a, b, c, d = _roster(competition)
    foreign = _roster(other, 2)[0]
    round_record = Round.objects.create(
        competition=competition, league_ordinal=1, serie_a_matchday=1
    )
    foreign_round = Round.objects.create(
        competition=other, league_ordinal=1, serie_a_matchday=1
    )
    first = Fixture.objects.create(
        competition=competition, round=round_record, home_team=a, away_team=b
    )
    assert set(
        FixtureParticipation.objects.filter(fixture_id=first.id).values_list(
            "team_id", "role"
        )
    ) == {(a.id, "home"), (b.id, "away")}
    for round_value, home, away in (
        (round_record, c, a),  # cross-role duplicate
        (round_record, b, d),
        (round_record, c, c),
        (round_record, c, foreign),
        (round_record, foreign, d),
        (foreign_round, c, d),
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            Fixture.objects.create(
                competition=competition,
                round=round_value,
                home_team=home,
                away_team=away,
            )
    for ordinal, day in ((1, 2), (2, 1), (39, 2), (2, 39), (0, 2)):
        with pytest.raises(IntegrityError), transaction.atomic():
            Round.objects.create(
                competition=competition, league_ordinal=ordinal, serie_a_matchday=day
            )
    with pytest.raises(IntegrityError), transaction.atomic():
        Team.objects.create(competition=competition, name="é" * 128)
    with pytest.raises(IntegrityError), transaction.atomic():
        FixtureParticipation.objects.filter(fixture_id=first.id).delete()
    second = Fixture.objects.create(
        competition=competition, round=round_record, home_team=c, away_team=d
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        Fixture.objects.filter(pk=second.id).update(home_team_id=b.id)
    assert FixtureParticipation.objects.count() == 4
    first.delete()
    assert FixtureParticipation.objects.count() == 2
    second.delete()
    assert not FixtureParticipation.objects.exists()


def test_delete_whole_draft_with_calendar() -> None:
    competition = _league()
    teams = _roster(competition, 2)
    result = _replace(competition, (RoundInput(1, 1, _pairs(teams)),))
    delete_draft(
        actor_id=competition.owner_id,
        competition_id=competition.id,
        expected_source_version=result.source_version,
    )
    assert not Competition.objects.exists()
    assert not Team.objects.exists() and not Round.objects.exists()
    assert not Fixture.objects.exists() and not FixtureParticipation.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_calendar_writes_share_source_version() -> None:
    competition = _league()
    teams = _roster(competition, 2)
    pairs = _pairs(teams)
    barrier = Barrier(2)
    expected = competition.source_version

    def replace_in_thread(day: int) -> bool:
        try:
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("SET LOCAL statement_timeout = '15s'")
                barrier.wait(timeout=10)
                replace_original_calendar(
                    actor_id=competition.owner_id,
                    competition_id=competition.id,
                    expected_source_version=expected,
                    rounds=(RoundInput(1, day, pairs),),
                )
            return True
        except StaleSourceVersion:
            return False
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(replace_in_thread, 1), pool.submit(replace_in_thread, 2)
        assert sorted([a.result(timeout=30), b.result(timeout=30)]) == [False, True]
    assert _read(competition).source_version == expected + 1
    assert FixtureParticipation.objects.count() == 2


@pytest.mark.django_db(transaction=True)
def test_concurrent_raw_cross_role_fixture_inserts() -> None:
    competition = _league()
    a, b, c, _ = _roster(competition)
    round_record = Round.objects.create(
        competition=competition, league_ordinal=1, serie_a_matchday=1
    )
    barrier = Barrier(2)

    def insert(home: Team, away: Team) -> bool:
        try:
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("SET LOCAL statement_timeout = '15s'")
                barrier.wait(timeout=10)
                Fixture.objects.create(
                    competition_id=competition.id,
                    round_id=round_record.id,
                    home_team_id=home.id,
                    away_team_id=away.id,
                )
            return True
        except IntegrityError:
            return False
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.submit(insert, a, b), pool.submit(insert, c, a)
        assert sorted([first.result(timeout=30), second.result(timeout=30)]) == [
            False,
            True,
        ]
    assert Fixture.objects.count() == 1
    assert FixtureParticipation.objects.count() == 2


def test_provider_sized_calendar_persistence() -> None:
    competition = _league()
    teams = _roster(competition, 10)
    rounds: list[RoundInput] = []
    for ordinal in range(1, 36):
        offset = (ordinal - 1) % len(teams)
        rotated = teams[offset:] + teams[:offset]
        rounds.append(RoundInput(ordinal, ordinal + 3, _pairs(rotated)))
    snapshot = _replace(competition, tuple(rounds))
    assert snapshot.source_version == 12
    assert len(snapshot.rounds) == 35
    assert snapshot.rounds[0].serie_a_matchday == 4
    assert snapshot.rounds[-1].serie_a_matchday == 38
    assert Fixture.objects.filter(competition=competition).count() == 175
    assert FixtureParticipation.objects.count() == 350
    assert _read(competition) == snapshot
    assert _replace(competition, tuple(rounds)) == snapshot


def test_child_version_exhaustion_rolls_back() -> None:
    competition = _league()
    maximum = 2**63 - 1
    Competition.objects.filter(pk=competition.id).update(source_version=maximum)
    with pytest.raises(CompetitionConflict):
        create_team(
            actor_id=competition.owner_id,
            competition_id=competition.id,
            expected_source_version=maximum,
            name="Rejected team",
        )
    assert not Team.objects.filter(competition=competition).exists()
    competition.refresh_from_db()
    assert competition.source_version == maximum

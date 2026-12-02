# SPDX-License-Identifier: AGPL-3.0-only

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from django.db import IntegrityError, connection, connections, transaction
from django.db.models.deletion import ProtectedError
from django.utils import timezone

from fantacalciodummysystem.accounts.models import User
from fantacalciodummysystem.competitions.calendar import replace_original_calendar
from fantacalciodummysystem.competitions.calendar_validation import (
    FixtureInput,
    RoundInput,
)
from fantacalciodummysystem.competitions.exceptions import (
    CompetitionConflict,
    CompetitionNotFound,
    StaleSourceVersion,
)
from fantacalciodummysystem.competitions.lifecycle import (
    activate_competition,
    complete_competition,
)
from fantacalciodummysystem.competitions.models import (
    Competition,
    CompetitionRevision,
    CompetitionSportingPolicy,
    Team,
)
from fantacalciodummysystem.competitions.revisions import (
    RevisionIntegrityError,
    freeze_revision,
    get_revision,
    list_revisions,
    verify_revision,
)
from fantacalciodummysystem.competitions.roster import create_team, rename_team
from fantacalciodummysystem.competitions.rules import select_rule_preset
from fantacalciodummysystem.competitions.scores import (
    confirm_score_basis,
    get_scores,
    update_scores,
)
from fantacalciodummysystem.competitions.scoring_validation import (
    CRD_DEFAULT_PRESET,
    ScoreStatus,
)
from fantacalciodummysystem.competitions.services import (
    archive_competition,
    create_competition,
    delete_draft,
)
from fantacalciodummysystem.competitions.snapshot_serialization import snapshot_digest
from fantacalciodummysystem.competitions.snapshot_validation import (
    NATIVE_REFERENCE_POLICY,
    RankingCriterion,
)
from fantacalciodummysystem.competitions.sporting_policy import (
    clear_sporting_policy,
    get_sporting_policy,
    select_native_reference_policy,
    set_sporting_policy,
)
from fantacalciodummysystem.competitions.validators import (
    MAX_SOURCE_VERSION,
    CompetitionMetadata,
)

pytestmark = [pytest.mark.integration, pytest.mark.django_db]


def _owner() -> User:
    return User.objects.create_user(
        f"{uuid4().hex}@example.com",
        display_name="Researcher",
        email_verified_at=timezone.now(),
    )


def _league() -> tuple[Competition, Team]:
    owner = _owner()
    competition = create_competition(
        actor_id=owner.id, metadata=CompetitionMetadata("League è", 2026)
    )
    a = create_team(
        actor_id=owner.id,
        competition_id=competition.id,
        expected_source_version=1,
        name="A",
    )
    b = create_team(
        actor_id=owner.id,
        competition_id=competition.id,
        expected_source_version=2,
        name="B",
    )
    replace_original_calendar(
        actor_id=owner.id,
        competition_id=competition.id,
        expected_source_version=3,
        rounds=(RoundInput(1, 4, (FixtureInput(a.id, b.id),)),),
    )
    select_rule_preset(
        actor_id=owner.id,
        competition_id=competition.id,
        expected_source_version=4,
        preset=CRD_DEFAULT_PRESET,
    )
    confirm_score_basis(
        actor_id=owner.id, competition_id=competition.id, expected_source_version=5
    )
    competition.refresh_from_db()
    return competition, a


def _freeze(competition: Competition, reason: str = "") -> CompetitionRevision:
    competition.refresh_from_db()
    return freeze_revision(
        actor_id=competition.owner_id,
        competition_id=competition.id,
        expected_source_version=competition.source_version,
        reason=reason,
    )


def _rename(competition: Competition, team: Team, name: str) -> None:
    competition.refresh_from_db()
    rename_team(
        actor_id=competition.owner_id,
        competition_id=competition.id,
        expected_source_version=competition.source_version,
        team_id=team.id,
        name=name,
    )


def test_freeze_is_idempotent_and_preserves_historical_content() -> None:
    competition, team = _league()
    version = competition.source_version
    first = _freeze(competition, " first ")
    assert first.revision_number == 1 and first.source_version == version
    assert first.reason == "first" and first.created_by_id == competition.owner_id
    assert _freeze(competition, "different reason").id == first.id
    competition.refresh_from_db()
    assert competition.source_version == version
    assert first.snapshot["sporting_policy"] is None
    assert (
        first.snapshot["native_reference"]["policy_compatibility"] == "unknown_policy"
    )
    _rename(competition, team, "Renamed")
    second = _freeze(competition)
    assert second.revision_number == 2 and second.content_sha256 != first.content_sha256
    _rename(competition, team, "A")
    third = _freeze(competition)
    assert third.revision_number == 3 and third.id != first.id
    assert third.content_sha256 == first.content_sha256
    historical = get_revision(
        actor_id=competition.owner_id,
        competition_id=competition.id,
        revision_id=first.id,
    )
    assert historical.snapshot == first.snapshot
    assert snapshot_digest(historical.snapshot) == historical.content_sha256
    assert [
        row.revision_number
        for row in list_revisions(
            actor_id=competition.owner_id, competition_id=competition.id
        )
    ] == [3, 2, 1]


def test_policy_is_explicit_versioned_and_frozen() -> None:
    competition, _ = _league()
    unknown = _freeze(competition)
    reference = select_native_reference_policy(
        actor_id=competition.owner_id,
        competition_id=competition.id,
        expected_source_version=competition.source_version,
    )
    assert reference.policy is not None
    assert (
        select_native_reference_policy(
            actor_id=competition.owner_id,
            competition_id=competition.id,
            expected_source_version=reference.source_version,
        )
        == reference
    )
    native = _freeze(competition)
    assert (
        native.snapshot["native_reference"]["policy_compatibility"]
        == "reference_compatible"
    )
    declared = set_sporting_policy(
        actor_id=competition.owner_id,
        competition_id=competition.id,
        expected_source_version=competition.source_version,
        configuration=replace(
            NATIVE_REFERENCE_POLICY, ranking_criteria=tuple(RankingCriterion)
        ),
    )
    assert declared.policy is not None
    assert (
        get_sporting_policy(
            actor_id=competition.owner_id, competition_id=competition.id
        )
        == declared
    )
    unsupported = _freeze(competition)
    assert (
        unsupported.snapshot["native_reference"]["policy_compatibility"]
        == "unsupported_policy"
    )
    assert unsupported.snapshot["sporting_policy"]["ranking_criteria"] == [
        item.value for item in RankingCriterion
    ]
    cleared = clear_sporting_policy(
        actor_id=competition.owner_id,
        competition_id=competition.id,
        expected_source_version=competition.source_version,
    )
    assert cleared.policy is None
    assert _freeze(competition).content_sha256 == unknown.content_sha256
    assert native.content_sha256 != unsupported.content_sha256


def test_lifecycle_and_draft_deletion_guards() -> None:
    competition, _ = _league()
    first = _freeze(competition)
    with pytest.raises(CompetitionConflict):
        delete_draft(
            actor_id=competition.owner_id,
            competition_id=competition.id,
            expected_source_version=competition.source_version,
        )
    with pytest.raises(ProtectedError):
        competition.delete()
    active = activate_competition(
        actor_id=competition.owner_id,
        competition_id=competition.id,
        expected_source_version=competition.source_version,
    )
    second = _freeze(active)
    assert second.content_sha256 == first.content_sha256
    observations = get_scores(actor_id=active.owner_id, competition_id=active.id)
    updated = update_scores(
        actor_id=active.owner_id,
        competition_id=active.id,
        expected_source_version=observations.source_version,
        scores=tuple(
            replace(item, status=ScoreStatus.FINAL) for item in observations.scores
        ),
    )
    completed = complete_competition(
        actor_id=active.owner_id,
        competition_id=active.id,
        expected_source_version=updated.source_version,
    )
    third = _freeze(completed)
    assert third.revision_number == 3
    archived = archive_competition(
        actor_id=completed.owner_id,
        competition_id=completed.id,
        expected_source_version=completed.source_version,
    )
    with pytest.raises(CompetitionConflict):
        _freeze(archived)
    assert (
        get_revision(
            actor_id=archived.owner_id, competition_id=archived.id, revision_id=third.id
        ).id
        == third.id
    )


def test_invalid_source_stale_and_owner_isolation() -> None:
    owner = _owner()
    draft = create_competition(
        actor_id=owner.id, metadata=CompetitionMetadata("Incomplete", 2026)
    )
    with pytest.raises(CompetitionConflict):
        _freeze(draft)
    competition, _ = _league()
    revision = _freeze(competition)
    with pytest.raises(StaleSourceVersion):
        freeze_revision(
            actor_id=competition.owner_id,
            competition_id=competition.id,
            expected_source_version=1,
        )
    owner.is_staff = True
    owner.is_superuser = True
    owner.save(update_fields=["is_staff", "is_superuser"])
    with pytest.raises(CompetitionNotFound):
        get_revision(
            actor_id=owner.id, competition_id=competition.id, revision_id=revision.id
        )
    with pytest.raises(CompetitionNotFound):
        list_revisions(actor_id=owner.id, competition_id=competition.id)
    with pytest.raises(CompetitionNotFound):
        freeze_revision(
            actor_id=owner.id,
            competition_id=competition.id,
            expected_source_version=competition.source_version,
        )
    with pytest.raises(CompetitionNotFound):
        get_revision(
            actor_id=owner.id, competition_id=draft.id, revision_id=revision.id
        )


def test_database_immutability_and_policy_constraints() -> None:
    competition, _ = _league()
    revision = _freeze(competition)
    with pytest.raises(IntegrityError), transaction.atomic():
        CompetitionRevision.objects.filter(pk=revision.id).update(reason="tampered")
    with pytest.raises(IntegrityError), transaction.atomic():
        CompetitionRevision.objects.filter(pk=revision.id).delete()
    with (
        pytest.raises(IntegrityError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "UPDATE competitions_competitionrevision SET reason = reason WHERE id = %s",
            [revision.id],
        )
    with (
        pytest.raises(IntegrityError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "DELETE FROM competitions_competitionrevision WHERE id = %s", [revision.id]
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        CompetitionSportingPolicy.objects.create(
            competition=competition,
            origin="declared",
            win_points=3,
            draw_points=1,
            loss_points=0,
            ranking_criteria=["championship_points", "championship_points"],
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        CompetitionSportingPolicy.objects.create(
            competition=competition,
            origin="native_reference",
            win_points=2,
            draw_points=1,
            loss_points=0,
            ranking_criteria=[
                "championship_points",
                "fantasy_total",
                "goal_difference",
            ],
        )
    verify_revision(revision)
    revision.content_sha256 = "0" * 64
    with pytest.raises(RevisionIntegrityError):
        verify_revision(revision)
    assert (
        get_revision(
            actor_id=competition.owner_id,
            competition_id=competition.id,
            revision_id=revision.id,
        ).content_sha256
        != revision.content_sha256
    )


def test_revision_number_exhaustion_and_same_version_integrity() -> None:
    competition, team = _league()
    first = _freeze(competition)
    Team.objects.filter(pk=team.id).update(name="Bypassed service")
    with pytest.raises(RevisionIntegrityError):
        _freeze(competition)
    Team.objects.filter(pk=team.id).update(name="A")
    # Insert is not protected by the immutability trigger; trusted service callers
    # must use freeze_revision. Seed a boundary row to exercise exhaustion.
    CompetitionRevision.objects.create(
        competition=competition,
        revision_number=MAX_SOURCE_VERSION,
        source_version=competition.source_version + 1,
        snapshot=first.snapshot,
        content_sha256=first.content_sha256,
        created_by_id=competition.owner_id,
    )
    _rename(competition, team, "B")
    _rename(competition, team, "C")
    with pytest.raises(CompetitionConflict):
        _freeze(competition)


@pytest.mark.django_db(transaction=True)
def test_concurrent_freeze_reuses_one_revision() -> None:
    competition, _ = _league()
    actor_id, competition_id, version = (
        competition.owner_id,
        competition.id,
        competition.source_version,
    )
    barrier = Barrier(2, timeout=10)

    def worker() -> UUID:
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET statement_timeout = '10s'")
            barrier.wait()
            return freeze_revision(
                actor_id=actor_id,
                competition_id=competition_id,
                expected_source_version=version,
            ).id
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker) for _ in range(2)]
        assert futures[0].result(timeout=20) == futures[1].result(timeout=20)
    assert CompetitionRevision.objects.filter(competition=competition).count() == 1
    competition.refresh_from_db()
    assert competition.source_version == version


def test_rollback_does_not_consume_revision_number() -> None:
    competition, _ = _league()
    with transaction.atomic():
        assert _freeze(competition).revision_number == 1
        transaction.set_rollback(True)
    assert not CompetitionRevision.objects.filter(competition=competition).exists()
    assert _freeze(competition).revision_number == 1


@pytest.mark.django_db(transaction=True)
def test_freeze_and_draft_deletion_are_serialized() -> None:
    competition, _ = _league()
    actor_id, competition_id, version = (
        competition.owner_id,
        competition.id,
        competition.source_version,
    )
    barrier = Barrier(2, timeout=10)

    def freeze() -> str:
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET statement_timeout = '10s'")
            barrier.wait()
            freeze_revision(
                actor_id=actor_id,
                competition_id=competition_id,
                expected_source_version=version,
            )
            return "frozen"
        except CompetitionNotFound:
            return "missing"
        finally:
            connections.close_all()

    def delete() -> str:
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET statement_timeout = '10s'")
            barrier.wait()
            delete_draft(
                actor_id=actor_id,
                competition_id=competition_id,
                expected_source_version=version,
            )
            return "deleted"
        except CompetitionConflict:
            return "protected"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        freezing, deleting = pool.submit(freeze), pool.submit(delete)
        result = (freezing.result(timeout=20), deleting.result(timeout=20))
    assert result in (("frozen", "protected"), ("missing", "deleted"))
    retained = result[0] == "frozen"
    assert Competition.objects.filter(pk=competition_id).exists() == retained
    assert (
        CompetitionRevision.objects.filter(competition_id=competition_id).exists()
        == retained
    )

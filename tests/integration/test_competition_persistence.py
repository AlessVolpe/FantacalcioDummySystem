# SPDX-License-Identifier: AGPL-3.0-only

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from django.db import IntegrityError, connection, connections, transaction
from django.db.models.deletion import ProtectedError
from django.utils import timezone

from fantacalciodummysystem.accounts.models import User
from fantacalciodummysystem.competitions.exceptions import (
    CompetitionAccessDenied,
    CompetitionConflict,
    CompetitionNotFound,
    InvalidCompetition,
    StaleSourceVersion,
)
from fantacalciodummysystem.competitions.models import (
    Competition,
    CompetitionLifecycleEvent,
)
from fantacalciodummysystem.competitions.services import (
    archive_competition,
    create_competition,
    delete_draft,
    get_competition,
    owned_competitions,
    update_competition,
)
from fantacalciodummysystem.competitions.validators import (
    MAX_SOURCE_VERSION,
    CompetitionMetadata,
    CompetitionStatus,
)

pytestmark = [pytest.mark.integration, pytest.mark.django_db]


@pytest.fixture
def owner() -> User:
    return User.objects.create_user(
        "owner@example.com", display_name="Owner", email_verified_at=timezone.now()
    )


@pytest.fixture
def other() -> User:
    return User.objects.create_user(
        "other@example.com", display_name="Other", email_verified_at=timezone.now()
    )


@pytest.fixture
def draft(owner: User) -> Competition:
    return create_competition(
        actor_id=owner.id,
        metadata=CompetitionMetadata(" League ", 1988, " Notes "),
    )


def test_creation_and_owner_scoped_list(
    owner: User, other: User, draft: Competition
) -> None:
    assert isinstance(draft.id, UUID)
    assert draft.owner_id == owner.id
    assert draft.name == "League"
    assert draft.description == "Notes"
    assert draft.season_label == "1988/1989"
    assert str(draft) == "League"
    assert draft.status == CompetitionStatus.DRAFT
    assert draft.source_version == 1
    assert draft.archived_at is None
    event = CompetitionLifecycleEvent.objects.get(competition=draft)
    assert event.actor_id == owner.id
    assert event.from_status is None
    assert event.to_status == CompetitionStatus.DRAFT
    assert event.source_version == 1
    assert event.occurred_at == draft.created_at == draft.updated_at
    duplicate = create_competition(
        actor_id=owner.id,
        metadata=CompetitionMetadata("League", 1988),
    )
    assert duplicate.id != draft.id
    foreign = create_competition(
        actor_id=other.id,
        metadata=CompetitionMetadata("League", 1988),
    )
    assert set(owned_competitions(actor_id=owner.id)) == {draft, duplicate}
    assert list(owned_competitions(actor_id=other.id)) == [foreign]
    assert get_competition(actor_id=owner.id, competition_id=draft.id) == draft


@pytest.mark.parametrize("privileged", [False, True])
def test_foreign_and_missing_competitions_are_inaccessible(
    other: User, draft: Competition, privileged: bool
) -> None:
    if privileged:
        other.is_staff = True
        other.is_superuser = True
        other.save(update_fields=["is_staff", "is_superuser"])
    for identifier in (draft.id, uuid4()):
        with pytest.raises(CompetitionNotFound, match="Competition not found"):
            get_competition(actor_id=other.id, competition_id=identifier)
        with pytest.raises(CompetitionNotFound):
            update_competition(
                actor_id=other.id,
                competition_id=identifier,
                expected_source_version=1,
                metadata=CompetitionMetadata("Foreign", 1988),
            )
        with pytest.raises(CompetitionNotFound):
            archive_competition(
                actor_id=other.id,
                competition_id=identifier,
                expected_source_version=1,
            )
        with pytest.raises(CompetitionNotFound):
            delete_draft(
                actor_id=other.id,
                competition_id=identifier,
                expected_source_version=1,
            )
    assert not owned_competitions(actor_id=other.id).exists()
    draft.refresh_from_db()
    assert draft.name == "League"
    assert draft.source_version == 1
    assert CompetitionLifecycleEvent.objects.filter(competition=draft).count() == 1


@pytest.mark.parametrize("state", ["inactive", "unverified", "missing"])
def test_current_account_eligibility_is_required(
    owner: User, draft: Competition, state: str
) -> None:
    actor_id = owner.id
    if state == "inactive":
        User.objects.filter(pk=actor_id).update(is_active=False)
    elif state == "unverified":
        User.objects.filter(pk=actor_id).update(email_verified_at=None)
    else:
        actor_id = uuid4()
    with pytest.raises(CompetitionAccessDenied):
        create_competition(actor_id=actor_id, metadata=CompetitionMetadata("New", 1988))
    with pytest.raises(CompetitionAccessDenied):
        owned_competitions(actor_id=actor_id)
    with pytest.raises(CompetitionAccessDenied):
        get_competition(actor_id=actor_id, competition_id=draft.id)
    with pytest.raises(CompetitionAccessDenied):
        update_competition(
            actor_id=actor_id,
            competition_id=draft.id,
            expected_source_version=1,
            metadata=CompetitionMetadata("Changed", 1988),
        )
    with pytest.raises(CompetitionAccessDenied):
        archive_competition(
            actor_id=actor_id,
            competition_id=draft.id,
            expected_source_version=1,
        )
    with pytest.raises(CompetitionAccessDenied):
        delete_draft(
            actor_id=actor_id,
            competition_id=draft.id,
            expected_source_version=1,
        )


def test_metadata_update_noop_and_stale_write(owner: User, draft: Competition) -> None:
    noop = update_competition(
        actor_id=owner.id,
        competition_id=draft.id,
        expected_source_version=1,
        metadata=CompetitionMetadata(" League ", 1988, "Notes"),
    )
    assert noop.source_version == 1 and noop.updated_at == draft.updated_at
    saved = update_competition(
        actor_id=owner.id,
        competition_id=draft.id,
        expected_source_version=1,
        metadata=CompetitionMetadata("New name", 1989, "Changed"),
    )
    assert saved.id == draft.id
    assert saved.source_version == 2
    assert saved.name == "New name" and saved.season_start_year == 1989
    assert saved.created_at == draft.created_at
    with pytest.raises(StaleSourceVersion):
        update_competition(
            actor_id=owner.id,
            competition_id=draft.id,
            expected_source_version=1,
            metadata=CompetitionMetadata("Stale", 1988),
        )
    with pytest.raises(StaleSourceVersion):
        delete_draft(
            actor_id=owner.id,
            competition_id=draft.id,
            expected_source_version=1,
        )
    with pytest.raises(InvalidCompetition):
        update_competition(
            actor_id=owner.id,
            competition_id=draft.id,
            expected_source_version=2,
            metadata=CompetitionMetadata("", 1988),
        )
    saved.refresh_from_db()
    assert saved.name == "New name" and saved.source_version == 2
    assert CompetitionLifecycleEvent.objects.filter(competition=saved).count() == 1


def test_archive_is_terminal_and_audited(owner: User, draft: Competition) -> None:
    archived = archive_competition(
        actor_id=owner.id,
        competition_id=draft.id,
        expected_source_version=1,
        reason="  End of research  ",
    )
    assert archived.source_version == 2
    assert archived.status == CompetitionStatus.ARCHIVED
    assert archived.archived_at == archived.updated_at
    events = list(CompetitionLifecycleEvent.objects.filter(competition=archived))
    assert [event.source_version for event in events] == [1, 2]
    assert events[1].from_status == CompetitionStatus.DRAFT
    assert events[1].to_status == CompetitionStatus.ARCHIVED
    assert events[1].actor_id == owner.id and events[1].reason == "End of research"
    assert events[1].occurred_at == archived.archived_at
    assert get_competition(actor_id=owner.id, competition_id=draft.id) == archived
    with pytest.raises(CompetitionConflict):
        update_competition(
            actor_id=owner.id,
            competition_id=draft.id,
            expected_source_version=2,
            metadata=CompetitionMetadata("No", 1988),
        )
    with pytest.raises(CompetitionConflict):
        archive_competition(
            actor_id=owner.id,
            competition_id=draft.id,
            expected_source_version=2,
        )
    with pytest.raises(CompetitionConflict):
        delete_draft(
            actor_id=owner.id,
            competition_id=draft.id,
            expected_source_version=2,
        )
    assert CompetitionLifecycleEvent.objects.filter(competition=archived).count() == 2


def test_draft_deletion_and_protected_owner(owner: User, draft: Competition) -> None:
    identifier = draft.id
    with pytest.raises(ProtectedError):
        owner.delete()
    delete_draft(
        actor_id=owner.id,
        competition_id=identifier,
        expected_source_version=1,
    )
    assert not Competition.objects.filter(pk=identifier).exists()
    assert not CompetitionLifecycleEvent.objects.filter(
        competition_id=identifier
    ).exists()
    assert User.objects.filter(pk=owner.id).exists()


def test_event_failure_rolls_back_create_and_archive(
    owner: User, draft: Competition
) -> None:
    with patch.object(
        CompetitionLifecycleEvent.objects,
        "create",
        side_effect=RuntimeError("test failure"),
    ):
        with pytest.raises(RuntimeError, match="test failure"):
            create_competition(
                actor_id=owner.id,
                metadata=CompetitionMetadata("Other", 1988),
            )
        with pytest.raises(RuntimeError, match="test failure"):
            archive_competition(
                actor_id=owner.id,
                competition_id=draft.id,
                expected_source_version=1,
            )
    draft.refresh_from_db()
    assert draft.status == CompetitionStatus.DRAFT and draft.archived_at is None
    assert draft.source_version == 1
    assert Competition.objects.count() == 1
    assert CompetitionLifecycleEvent.objects.count() == 1


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", ""),
        ("description", "x" * 2001),
        ("season_start_year", 1987),
        ("season_start_year", 9999),
        ("status", "invalid"),
        ("source_version", 0),
        ("status", "archived"),
    ],
)
def test_database_rejects_invalid_competition_fields(
    draft: Competition, field: str, value: object
) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        Competition.objects.filter(pk=draft.id).update(**{field: value})
    assert Competition.objects.filter(pk=draft.id, source_version=1).exists()


def test_database_rejects_unexpected_archive_timestamp(draft: Competition) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        Competition.objects.filter(pk=draft.id).update(archived_at=timezone.now())


@pytest.mark.parametrize(
    ("previous", "target", "version"),
    [
        (None, "archived", 2),
        (None, "draft", 2),
        ("archived", "draft", 2),
        ("draft", "completed", 2),
        ("draft", "active", 1),
        ("draft", "archived", 0),
        (None, "draft", 1),
    ],
)
def test_database_rejects_invalid_or_duplicate_events(
    owner: User,
    draft: Competition,
    previous: str | None,
    target: str,
    version: int,
) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        CompetitionLifecycleEvent.objects.create(
            competition=draft,
            actor=owner,
            from_status=previous,
            to_status=target,
            source_version=version,
        )
    assert CompetitionLifecycleEvent.objects.filter(competition=draft).count() == 1


def test_version_exhaustion_is_a_conflict(owner: User, draft: Competition) -> None:
    Competition.objects.filter(pk=draft.id).update(source_version=MAX_SOURCE_VERSION)
    with pytest.raises(CompetitionConflict, match="exhausted"):
        archive_competition(
            actor_id=owner.id,
            competition_id=draft.id,
            expected_source_version=MAX_SOURCE_VERSION,
        )
    draft.refresh_from_db()
    assert draft.status == CompetitionStatus.DRAFT
    assert draft.source_version == MAX_SOURCE_VERSION


@pytest.mark.django_db(transaction=True)
def test_concurrent_archive_allows_one_winner(owner: User, draft: Competition) -> None:
    # Each worker uses its own connection. The barrier releases both competing
    # transactions; local SQL timeouts bound both lock and statement waits.
    barrier = Barrier(2)
    actor_id, competition_id = owner.id, draft.id

    def archive(reason: str) -> bool:
        try:
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("SET LOCAL lock_timeout = '10s'")
                    cursor.execute("SET LOCAL statement_timeout = '15s'")
                barrier.wait(timeout=15)
                archive_competition(
                    actor_id=actor_id,
                    competition_id=competition_id,
                    expected_source_version=1,
                    reason=reason,
                )
        except StaleSourceVersion:
            return False
        finally:
            connections.close_all()
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(archive, "first")
        second = pool.submit(archive, "second")
        assert sorted([first.result(timeout=40), second.result(timeout=40)]) == [
            False,
            True,
        ]
    draft.refresh_from_db()
    assert draft.status == CompetitionStatus.ARCHIVED and draft.source_version == 2
    assert CompetitionLifecycleEvent.objects.filter(competition=draft).count() == 2
    event = CompetitionLifecycleEvent.objects.get(competition=draft, source_version=2)
    assert event.reason in {"first", "second"}

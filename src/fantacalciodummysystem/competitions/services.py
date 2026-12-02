# SPDX-License-Identifier: AGPL-3.0-only

"""Owner-scoped operations; callers supply the trusted authenticated actor ID.

Writes lock the actor first, then the competition, in a transaction. Child
aggregate operations must follow the same lock order in later milestones.
"""

from collections.abc import Generator
from contextlib import contextmanager
from uuid import UUID

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from fantacalciodummysystem.accounts.models import User

from .exceptions import (
    CompetitionAccessDenied,
    CompetitionConflict,
    CompetitionNotFound,
    StaleSourceVersion,
)
from .models import (
    Competition,
    CompetitionLifecycleEvent,
    CompetitionRevision,
    Round,
    Score,
    ScoreCorrection,
)
from .validators import (
    MAX_REASON_LENGTH,
    CompetitionMetadata,
    CompetitionStatus,
    next_source_version,
    normalize_metadata,
    normalize_text,
    validate_source_version,
    validate_transition,
)


def _eligible_accounts() -> QuerySet[User]:
    return User.objects.filter(is_active=True, email_verified_at__isnull=False)


def _require_actor(actor_id: UUID, *, lock: bool = False) -> None:
    queryset = _eligible_accounts()
    if lock:
        queryset = queryset.select_for_update()
    try:
        queryset.get(pk=actor_id)
    except User.DoesNotExist as exc:
        raise CompetitionAccessDenied("Active verified account required") from exc


def owned_competitions(*, actor_id: UUID) -> QuerySet[Competition]:
    _require_actor(actor_id)
    return Competition.objects.filter(
        owner_id=actor_id, owner__is_active=True, owner__email_verified_at__isnull=False
    )


def get_competition(*, actor_id: UUID, competition_id: UUID) -> Competition:
    try:
        return owned_competitions(actor_id=actor_id).get(pk=competition_id)
    except Competition.DoesNotExist as exc:
        raise CompetitionNotFound("Competition not found") from exc


def _lock_owned_competition(*, actor_id: UUID, competition_id: UUID) -> Competition:
    # Called only within an outer transaction. Never lock a foreign competition.
    _require_actor(actor_id, lock=True)
    try:
        competition = Competition.objects.select_for_update().get(
            pk=competition_id, owner_id=actor_id
        )
    except Competition.DoesNotExist as exc:
        raise CompetitionNotFound("Competition not found") from exc
    return competition


@contextmanager
def locked_source(*, actor_id: UUID, competition_id: UUID) -> Generator[Competition]:
    """Hold the aggregate lock while constructing a consistent read or response.

    Callers may invoke the existing domain operations within this transaction;
    their nested atomic blocks retain the account-first lock order. Never use
    this as permission to mutate a model outside its domain service.
    """
    with transaction.atomic():
        yield _lock_owned_competition(actor_id=actor_id, competition_id=competition_id)


def list_lifecycle_events(
    *, actor_id: UUID, competition_id: UUID
) -> QuerySet[CompetitionLifecycleEvent]:
    get_competition(actor_id=actor_id, competition_id=competition_id)
    return CompetitionLifecycleEvent.objects.filter(
        competition_id=competition_id,
        competition__owner_id=actor_id,
        competition__owner__is_active=True,
        competition__owner__email_verified_at__isnull=False,
    ).order_by("-source_version")


def list_score_corrections(
    *, actor_id: UUID, competition_id: UUID
) -> QuerySet[ScoreCorrection]:
    get_competition(actor_id=actor_id, competition_id=competition_id)
    return ScoreCorrection.objects.filter(
        competition_id=competition_id,
        competition__owner_id=actor_id,
        competition__owner__is_active=True,
        competition__owner__email_verified_at__isnull=False,
    ).order_by("-source_version", "serie_a_matchday", "team_id")


def _locked_competition(
    *, actor_id: UUID, competition_id: UUID, expected_source_version: int
) -> Competition:
    competition = _lock_owned_competition(
        actor_id=actor_id, competition_id=competition_id
    )
    expected = validate_source_version(expected_source_version)
    if competition.source_version != expected:
        raise StaleSourceVersion("Competition source version is stale")
    return competition


def _require_draft(competition: Competition) -> None:
    if competition.status != CompetitionStatus.DRAFT:
        raise CompetitionConflict("Only draft competitions can be edited in this phase")


def _require_editable(competition: Competition) -> None:
    if competition.status not in (CompetitionStatus.DRAFT, CompetitionStatus.ACTIVE):
        raise CompetitionConflict("Only draft or active competitions can be edited")


def _advance_source(competition: Competition) -> None:
    """Advance the locked aggregate once for a committed child mutation."""
    competition.source_version = next_source_version(competition.source_version)
    competition.updated_at = timezone.now()
    competition.save(update_fields=["source_version", "updated_at"])


@transaction.atomic
def create_competition(*, actor_id: UUID, metadata: CompetitionMetadata) -> Competition:
    _require_actor(actor_id, lock=True)
    data = normalize_metadata(metadata)
    now = timezone.now()
    competition = Competition.objects.create(
        owner_id=actor_id,
        name=data.name,
        description=data.description,
        season_start_year=data.season_start_year,
        created_at=now,
        updated_at=now,
    )
    CompetitionLifecycleEvent.objects.create(
        competition=competition,
        actor_id=actor_id,
        from_status=None,
        to_status=CompetitionStatus.DRAFT,
        source_version=competition.source_version,
        occurred_at=now,
    )
    return competition


@transaction.atomic
def update_competition(
    *,
    actor_id: UUID,
    competition_id: UUID,
    expected_source_version: int,
    metadata: CompetitionMetadata,
) -> Competition:
    competition = _locked_competition(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
    )
    _require_editable(competition)
    data = normalize_metadata(metadata)
    if data == CompetitionMetadata(
        name=competition.name,
        description=competition.description,
        season_start_year=competition.season_start_year,
    ):
        return competition
    if (
        data.season_start_year != competition.season_start_year
        and Round.objects.filter(competition=competition).exists()
    ):
        raise CompetitionConflict("Clear the calendar before changing the season")
    competition.name = data.name
    competition.description = data.description
    competition.season_start_year = data.season_start_year
    competition.source_version = next_source_version(competition.source_version)
    competition.updated_at = timezone.now()
    competition.save(
        update_fields=[
            "name",
            "description",
            "season_start_year",
            "source_version",
            "updated_at",
        ]
    )
    return competition


@transaction.atomic
def archive_competition(
    *,
    actor_id: UUID,
    competition_id: UUID,
    expected_source_version: int,
    reason: str = "",
) -> Competition:
    competition = _locked_competition(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
    )
    validate_transition(competition.status, CompetitionStatus.ARCHIVED)
    clean_reason = normalize_text(reason, field="reason", maximum=MAX_REASON_LENGTH)
    previous_status = competition.status
    now = timezone.now()
    competition.status = CompetitionStatus.ARCHIVED
    competition.source_version = next_source_version(competition.source_version)
    competition.updated_at = now
    competition.archived_at = now
    competition.save(
        update_fields=["status", "source_version", "updated_at", "archived_at"]
    )
    CompetitionLifecycleEvent.objects.create(
        competition=competition,
        actor_id=actor_id,
        from_status=previous_status,
        to_status=competition.status,
        source_version=competition.source_version,
        occurred_at=now,
        reason=clean_reason,
    )
    return competition


@transaction.atomic
def delete_draft(
    *, actor_id: UUID, competition_id: UUID, expected_source_version: int
) -> None:
    competition = _locked_competition(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
    )
    if competition.status != CompetitionStatus.DRAFT:
        raise CompetitionConflict("Only draft competitions can be deleted")
    if CompetitionRevision.objects.filter(competition=competition).exists():
        raise CompetitionConflict("Competitions with revisions cannot be deleted")
    # Explicit aggregate deletion may remove the original calendar; remove
    # its fixtures first so protected team references cannot obstruct cleanup.
    Score.objects.filter(competition=competition).delete()
    Round.objects.filter(competition=competition).delete()
    competition.delete()

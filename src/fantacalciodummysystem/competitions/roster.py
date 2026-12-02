# SPDX-License-Identifier: AGPL-3.0-only

"""Owner-scoped roster operations for draft competitions."""

from uuid import UUID

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from .calendar_validation import MAX_TEAMS, normalize_team_name
from .exceptions import CompetitionConflict, CompetitionNotFound
from .models import Competition, Round, Team
from .services import (
    _advance_source,
    _locked_competition,
    _require_draft,
    _require_editable,
    get_competition,
)


def list_teams(*, actor_id: UUID, competition_id: UUID) -> QuerySet[Team]:
    get_competition(actor_id=actor_id, competition_id=competition_id)
    return Team.objects.filter(
        competition_id=competition_id,
        competition__owner_id=actor_id,
        competition__owner__is_active=True,
        competition__owner__email_verified_at__isnull=False,
    )


def get_team(*, actor_id: UUID, competition_id: UUID, team_id: UUID) -> Team:
    try:
        return list_teams(actor_id=actor_id, competition_id=competition_id).get(
            pk=team_id
        )
    except Team.DoesNotExist as exc:
        raise CompetitionNotFound("Team not found") from exc


def _team_in_competition(competition: Competition, team_id: UUID) -> Team:
    try:
        return Team.objects.get(competition=competition, pk=team_id)
    except Team.DoesNotExist as exc:
        raise CompetitionNotFound("Team not found") from exc


def _require_empty_calendar(competition: Competition) -> None:
    if Round.objects.filter(competition=competition).exists():
        raise CompetitionConflict(
            "Clear the calendar before changing roster membership"
        )


@transaction.atomic
def create_team(
    *, actor_id: UUID, competition_id: UUID, expected_source_version: int, name: str
) -> Team:
    competition = _locked_competition(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
    )
    _require_draft(competition)
    _require_empty_calendar(competition)
    if Team.objects.filter(competition=competition).count() >= MAX_TEAMS:
        raise CompetitionConflict("Maximum roster size reached")
    clean_name = normalize_team_name(name)
    now = timezone.now()
    team = Team.objects.create(
        competition=competition, name=clean_name, created_at=now, updated_at=now
    )
    _advance_source(competition)
    return team


@transaction.atomic
def rename_team(
    *,
    actor_id: UUID,
    competition_id: UUID,
    expected_source_version: int,
    team_id: UUID,
    name: str,
) -> Team:
    competition = _locked_competition(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
    )
    _require_editable(competition)
    team = _team_in_competition(competition, team_id)
    clean_name = normalize_team_name(name)
    if team.name != clean_name:
        team.name = clean_name
        team.updated_at = timezone.now()
        team.save(update_fields=["name", "updated_at"])
        _advance_source(competition)
    team.competition = competition
    return team


@transaction.atomic
def delete_team(
    *, actor_id: UUID, competition_id: UUID, expected_source_version: int, team_id: UUID
) -> Competition:
    competition = _locked_competition(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
    )
    _require_draft(competition)
    team = _team_in_competition(competition, team_id)
    _require_empty_calendar(competition)
    team.delete()
    _advance_source(competition)
    return competition

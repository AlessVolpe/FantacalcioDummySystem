# SPDX-License-Identifier: AGPL-3.0-only

import uuid
from typing import TYPE_CHECKING, override

from django.conf import settings
from django.core.validators import (
    MaxLengthValidator,
    MaxValueValidator,
    MinValueValidator,
)
from django.db import models
from django.db.models.functions import Length
from django.db.models.lookups import LessThanOrEqual
from django.utils import timezone

from .calendar_validation import MAX_MATCHDAYS, MAX_TEAM_NAME_BYTES
from .validators import (
    MAX_DESCRIPTION_LENGTH,
    MAX_NAME_LENGTH,
    MAX_REASON_LENGTH,
    MAX_SEASON_START_YEAR,
    MIN_SEASON_START_YEAR,
    CompetitionStatus,
)


class Competition(models.Model):
    if TYPE_CHECKING:
        # Django supplies this descriptor at runtime via AUTH_USER_MODEL.
        owner_id: uuid.UUID

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="competitions"
    )
    name = models.CharField(max_length=MAX_NAME_LENGTH)
    description = models.TextField(
        blank=True, validators=[MaxLengthValidator(MAX_DESCRIPTION_LENGTH)]
    )
    season_start_year = models.PositiveSmallIntegerField(
        validators=[
            MinValueValidator(MIN_SEASON_START_YEAR),
            MaxValueValidator(MAX_SEASON_START_YEAR),
        ]
    )
    status = models.CharField(
        max_length=9, choices=CompetitionStatus.choices, default=CompetitionStatus.DRAFT
    )
    source_version = models.PositiveBigIntegerField(default=1, editable=False)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(default=timezone.now, editable=False)
    archived_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(name=""), name="competition_name_nonempty"
            ),
            models.CheckConstraint(
                condition=LessThanOrEqual(
                    Length("description"), MAX_DESCRIPTION_LENGTH
                ),
                name="competition_description_length",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    season_start_year__gte=MIN_SEASON_START_YEAR,
                    season_start_year__lte=MAX_SEASON_START_YEAR,
                ),
                name="competition_season_range",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=CompetitionStatus.values),
                name="competition_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(source_version__gte=1),
                name="competition_source_version_positive",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        status=CompetitionStatus.ARCHIVED, archived_at__isnull=False
                    )
                    | (
                        ~models.Q(status=CompetitionStatus.ARCHIVED)
                        & models.Q(archived_at__isnull=True)
                    )
                ),
                name="competition_archive_timestamp_consistent",
            ),
        ]

    @property
    def season_label(self) -> str:
        return f"{self.season_start_year}/{self.season_start_year + 1}"

    @override
    def __str__(self) -> str:
        return self.name


class CompetitionLifecycleEvent(models.Model):
    """Append-only through domain services; retained while the competition exists."""

    if TYPE_CHECKING:
        actor_id: uuid.UUID

    competition = models.ForeignKey(
        Competition, on_delete=models.CASCADE, related_name="lifecycle_events"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="competition_lifecycle_events",
    )
    from_status = models.CharField(
        max_length=9, choices=CompetitionStatus.choices, null=True, blank=True
    )
    to_status = models.CharField(max_length=9, choices=CompetitionStatus.choices)
    source_version = models.PositiveBigIntegerField(editable=False)
    occurred_at = models.DateTimeField(default=timezone.now, editable=False)
    reason = models.CharField(max_length=MAX_REASON_LENGTH, blank=True)

    class Meta:
        ordering = ["source_version"]
        constraints = [
            models.UniqueConstraint(
                fields=["competition", "source_version"],
                name="competition_lifecycle_version_unique",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        from_status__isnull=True,
                        to_status=CompetitionStatus.DRAFT,
                        source_version=1,
                    )
                    | (
                        models.Q(from_status__isnull=False, source_version__gt=1)
                        & (
                            models.Q(
                                from_status="draft",
                                to_status__in=["active", "archived"],
                            )
                            | models.Q(
                                from_status="active",
                                to_status__in=["completed", "archived"],
                            )
                            | models.Q(
                                from_status="completed",
                                to_status__in=["active", "archived"],
                            )
                        )
                    )
                ),
                name="competition_lifecycle_transition_valid",
            ),
        ]


class Team(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    competition = models.ForeignKey(
        Competition, on_delete=models.CASCADE, related_name="teams"
    )
    name = models.CharField(max_length=MAX_TEAM_NAME_BYTES)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(name=""), name="team_name_nonempty"
            ),
            models.CheckConstraint(
                condition=LessThanOrEqual(
                    models.Func(
                        "name",
                        function="OCTET_LENGTH",
                        output_field=models.IntegerField(),
                    ),
                    MAX_TEAM_NAME_BYTES,
                ),
                name="team_name_utf8_bytes",
            ),
            # Target key for the PostgreSQL composite fixture foreign keys.
            models.UniqueConstraint(
                fields=["competition", "id"], name="team_competition_id_unique"
            ),
        ]

    @override
    def __str__(self) -> str:
        return self.name


class Round(models.Model):
    competition = models.ForeignKey(
        Competition, on_delete=models.CASCADE, related_name="rounds"
    )
    league_ordinal = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(MAX_MATCHDAYS)]
    )
    serie_a_matchday = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(MAX_MATCHDAYS)]
    )

    class Meta:
        ordering = ["league_ordinal"]
        constraints = [
            models.UniqueConstraint(
                fields=["competition", "id"], name="round_competition_id_unique"
            ),
            models.UniqueConstraint(
                fields=["competition", "league_ordinal"],
                name="round_competition_ordinal_unique",
            ),
            models.UniqueConstraint(
                fields=["competition", "serie_a_matchday"],
                name="round_competition_matchday_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    league_ordinal__gte=1, league_ordinal__lte=MAX_MATCHDAYS
                ),
                name="round_ordinal_range",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    serie_a_matchday__gte=1, serie_a_matchday__lte=MAX_MATCHDAYS
                ),
                name="round_matchday_range",
            ),
        ]


class Fixture(models.Model):
    # The redundant competition key enables declarative composite foreign keys
    # to the round and both teams (see migration 0002).
    competition = models.ForeignKey(
        Competition, on_delete=models.CASCADE, related_name="fixtures"
    )
    round = models.ForeignKey(Round, on_delete=models.CASCADE, related_name="fixtures")
    home_team = models.ForeignKey(
        Team, on_delete=models.RESTRICT, related_name="home_fixtures"
    )
    away_team = models.ForeignKey(
        Team, on_delete=models.RESTRICT, related_name="away_fixtures"
    )

    class Meta:
        ordering = ["round_id", "home_team_id", "away_team_id"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(home_team=models.F("away_team")),
                name="fixture_distinct_teams",
            ),
        ]


class FixtureParticipation(models.Model):
    """Internal trigger-owned index; never mutate it through domain services.

    Scalar identifiers are deliberate: the migration supplies the fixture FK
    with SQL ON DELETE CASCADE. Django must not collect and delete derived rows
    independently of their fixtures. Keeping this model managed includes the
    table in Django's test flush and migration state.
    """

    fixture_id = models.PositiveBigIntegerField(editable=False)
    round_id = models.PositiveBigIntegerField(editable=False)
    team_id = models.UUIDField(editable=False)
    role = models.CharField(max_length=4, editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["round_id", "team_id"],
                name="fixture_participation_round_team_unique",
            ),
            models.UniqueConstraint(
                fields=["fixture_id", "role"], name="fixture_participation_role_unique"
            ),
            models.CheckConstraint(
                condition=models.Q(role__in=["home", "away"]),
                name="fixture_participation_role_valid",
            ),
        ]

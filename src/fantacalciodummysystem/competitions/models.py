# SPDX-License-Identifier: AGPL-3.0-only

import uuid
from typing import TYPE_CHECKING, override

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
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
from .scoring_validation import (
    CRD_DEFAULT_PRESET,
    MAX_U32,
    RULE_FORMAT_VERSION,
    ScoreStatus,
)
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
    score_basis_confirmed = models.BooleanField(default=False)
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


class Score(models.Model):
    if TYPE_CHECKING:
        team_id: uuid.UUID
        round_id: int
        competition_id: uuid.UUID

    competition = models.ForeignKey(
        Competition, on_delete=models.CASCADE, related_name="scores"
    )
    round = models.ForeignKey(Round, on_delete=models.CASCADE, related_name="scores")
    team = models.ForeignKey(Team, on_delete=models.RESTRICT, related_name="scores")
    points_tenths = models.PositiveBigIntegerField(default=0)
    status = models.CharField(
        max_length=7, choices=ScoreStatus.choices, default=ScoreStatus.PENDING
    )
    updated_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        ordering = ["round_id", "team_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["round", "team"], name="score_round_team_unique"
            ),
            models.CheckConstraint(
                condition=models.Q(points_tenths__lte=MAX_U32), name="score_points_u32"
            ),
            models.CheckConstraint(
                condition=models.Q(status="FINAL")
                | models.Q(status="PENDING", points_tenths=0),
                name="score_status_valid",
            ),
        ]


class CompetitionRules(models.Model):
    competition = models.OneToOneField(
        Competition, on_delete=models.CASCADE, related_name="rules"
    )
    format_version = models.PositiveSmallIntegerField(
        default=RULE_FORMAT_VERSION, editable=False
    )
    preset = models.CharField(max_length=32, blank=True)
    goal_thresholds_tenths = ArrayField(models.PositiveBigIntegerField(), size=8)
    post_eighth_step_tenths = models.PositiveBigIntegerField()
    limit_victory_enabled = models.BooleanField()
    limit_victory_max_gap_tenths = models.PositiveBigIntegerField()
    limit_victory_include_subthreshold = models.BooleanField()
    limit_draw_enabled = models.BooleanField()
    limit_draw_min_gap_tenths = models.PositiveBigIntegerField()
    limit_draw_include_subthreshold = models.BooleanField()
    home_advantage_enabled = models.BooleanField()
    home_advantage_tenths = models.PositiveBigIntegerField()
    home_advantage_exclude_final_cycle = models.BooleanField()
    updated_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(format_version=1), name="rules_format_v1"
            ),
            models.CheckConstraint(
                condition=models.Q(preset__in=["", CRD_DEFAULT_PRESET]),
                name="rules_preset_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    post_eighth_step_tenths__gte=1,
                    post_eighth_step_tenths__lte=MAX_U32,
                    limit_victory_max_gap_tenths__lte=MAX_U32,
                    limit_draw_min_gap_tenths__lte=MAX_U32,
                    home_advantage_tenths__lte=MAX_U32,
                ),
                name="rules_numeric_range",
            ),
            models.CheckConstraint(
                condition=models.Q(home_advantage_enabled=False)
                | models.Q(home_advantage_tenths__gt=0),
                name="rules_enabled_bonus_positive",
            ),
        ]


class ScoreCorrection(models.Model):
    """Append-only service history of changes to previously FINAL observations."""

    if TYPE_CHECKING:
        actor_id: uuid.UUID

    competition = models.ForeignKey(
        Competition, on_delete=models.CASCADE, related_name="score_corrections"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="score_corrections",
    )
    # Deliberately retain historical identifiers even after a reset and remap.
    team_id = models.UUIDField(editable=False)
    serie_a_matchday = models.PositiveSmallIntegerField(editable=False)
    old_points_tenths = models.PositiveBigIntegerField(editable=False)
    new_points_tenths = models.PositiveBigIntegerField(editable=False)
    new_status = models.CharField(
        max_length=7, choices=ScoreStatus.choices, editable=False
    )
    reason = models.CharField(max_length=MAX_REASON_LENGTH)
    source_version = models.PositiveBigIntegerField(editable=False)
    occurred_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        ordering = ["source_version", "serie_a_matchday", "team_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["competition", "source_version", "team_id", "serie_a_matchday"],
                name="score_correction_cell_version_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    serie_a_matchday__gte=1,
                    serie_a_matchday__lte=MAX_MATCHDAYS,
                    old_points_tenths__lte=MAX_U32,
                    new_points_tenths__lte=MAX_U32,
                    source_version__gte=2,
                )
                & ~models.Q(reason=""),
                name="score_correction_range",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(new_status="FINAL")
                    & ~models.Q(old_points_tenths=models.F("new_points_tenths"))
                )
                | models.Q(new_status="PENDING", new_points_tenths=0),
                name="score_correction_change_valid",
            ),
        ]


class CompetitionSportingPolicy(models.Model):
    """Explicit sporting policy; absent row means unknown, not native defaults."""

    competition = models.OneToOneField(
        Competition, on_delete=models.CASCADE, related_name="sporting_policy"
    )
    format_version = models.PositiveSmallIntegerField(default=1, editable=False)
    origin = models.CharField(max_length=16)
    win_points = models.PositiveBigIntegerField()
    draw_points = models.PositiveBigIntegerField()
    loss_points = models.PositiveBigIntegerField()
    ranking_criteria = ArrayField(models.CharField(max_length=32), size=6)
    updated_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(format_version=1), name="sporting_policy_format_v1"
            ),
            models.CheckConstraint(
                condition=models.Q(origin__in=["declared", "native_reference"]),
                name="sporting_policy_origin_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    win_points__lte=MAX_U32,
                    draw_points__lte=MAX_U32,
                    loss_points__lte=MAX_U32,
                ),
                name="sporting_policy_points_u32",
            ),
        ]


class CompetitionRevision(models.Model):
    """Immutable self-contained research input, not a native request or result."""

    if TYPE_CHECKING:
        competition_id: uuid.UUID
        created_by_id: uuid.UUID

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    competition = models.ForeignKey(
        Competition, on_delete=models.PROTECT, related_name="revisions"
    )
    revision_number = models.PositiveBigIntegerField(editable=False)
    source_version = models.PositiveBigIntegerField(editable=False)
    format_version = models.PositiveSmallIntegerField(default=1, editable=False)
    snapshot = models.JSONField(editable=False)
    content_sha256 = models.CharField(max_length=64, editable=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_competition_revisions",
    )
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    reason = models.CharField(max_length=MAX_REASON_LENGTH, blank=True)

    class Meta:
        ordering = ["-revision_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["competition", "revision_number"],
                name="competition_revision_number_unique",
            ),
            models.UniqueConstraint(
                fields=["competition", "source_version"],
                name="competition_revision_source_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(revision_number__gte=1, source_version__gte=1),
                name="competition_revision_versions_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(format_version=1),
                name="competition_revision_format_v1",
            ),
            models.CheckConstraint(
                condition=models.Q(content_sha256__regex=r"^[0-9a-f]{64}$"),
                name="competition_revision_digest_valid",
            ),
        ]


class CompetitionImport(models.Model):
    """Effective authorized import evidence; raw upload bytes are never stored."""

    if TYPE_CHECKING:
        competition_id: uuid.UUID
        created_by_id: uuid.UUID

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    competition = models.ForeignKey(
        Competition, on_delete=models.CASCADE, related_name="imports"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_competition_imports",
    )
    source_version = models.PositiveBigIntegerField(editable=False)
    source_format = models.CharField(max_length=40, editable=False)
    source_sha256 = models.CharField(max_length=64, editable=False)
    evidence = models.JSONField(editable=False)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        ordering = ["-source_version"]
        constraints = [
            models.UniqueConstraint(
                fields=["competition", "source_version"],
                name="competition_import_source_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(source_version__gte=2),
                name="competition_import_version_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    source_format__in=["fds-json-v1", "fantacalcio-calendar-xlsx-v1"]
                ),
                name="competition_import_format_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(source_sha256__regex=r"^[0-9a-f]{64}$"),
                name="competition_import_digest_valid",
            ),
        ]

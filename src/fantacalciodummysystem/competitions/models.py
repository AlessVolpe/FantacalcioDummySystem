# SPDX-License-Identifier: AGPL-3.0-only

import uuid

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

from .validators import (
    MAX_DESCRIPTION_LENGTH,
    MAX_NAME_LENGTH,
    MAX_REASON_LENGTH,
    MAX_SEASON_START_YEAR,
    MIN_SEASON_START_YEAR,
    CompetitionStatus,
)


class Competition(models.Model):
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

    def __str__(self) -> str:
        return self.name


class CompetitionLifecycleEvent(models.Model):
    """Append-only through domain services; retained while the competition exists."""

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

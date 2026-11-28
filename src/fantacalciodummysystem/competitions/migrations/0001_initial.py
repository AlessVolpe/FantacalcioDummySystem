# SPDX-License-Identifier: AGPL-3.0-only

import uuid

import django.db.models.deletion
from django.conf import settings
from django.core.validators import (
    MaxLengthValidator,
    MaxValueValidator,
    MinValueValidator,
)
from django.db import migrations, models
from django.db.models.functions import Length
from django.db.models.lookups import LessThanOrEqual
from django.utils import timezone


class Migration(migrations.Migration):
    initial = True
    dependencies = [migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(
            name="Competition",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("name", models.CharField(max_length=150)),
                (
                    "description",
                    models.TextField(blank=True, validators=[MaxLengthValidator(2000)]),
                ),
                (
                    "season_start_year",
                    models.PositiveSmallIntegerField(
                        validators=[MinValueValidator(1988), MaxValueValidator(9998)]
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("draft", "Draft"),
                            ("active", "Active"),
                            ("completed", "Completed"),
                            ("archived", "Archived"),
                        ],
                        default="draft",
                        max_length=9,
                    ),
                ),
                (
                    "source_version",
                    models.PositiveBigIntegerField(default=1, editable=False),
                ),
                (
                    "created_at",
                    models.DateTimeField(default=timezone.now, editable=False),
                ),
                (
                    "updated_at",
                    models.DateTimeField(default=timezone.now, editable=False),
                ),
                (
                    "archived_at",
                    models.DateTimeField(blank=True, editable=False, null=True),
                ),
                (
                    "owner",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="competitions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ["-created_at", "id"],
                "constraints": [
                    models.CheckConstraint(
                        condition=~models.Q(name=""), name="competition_name_nonempty"
                    ),
                    models.CheckConstraint(
                        condition=LessThanOrEqual(Length("description"), 2000),
                        name="competition_description_length",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            season_start_year__gte=1988, season_start_year__lte=9998
                        ),
                        name="competition_season_range",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            status__in=["draft", "active", "completed", "archived"]
                        ),
                        name="competition_status_valid",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(source_version__gte=1),
                        name="competition_source_version_positive",
                    ),
                    models.CheckConstraint(
                        condition=(
                            models.Q(status="archived", archived_at__isnull=False)
                            | (
                                ~models.Q(status="archived")
                                & models.Q(archived_at__isnull=True)
                            )
                        ),
                        name="competition_archive_timestamp_consistent",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="CompetitionLifecycleEvent",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "from_status",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("draft", "Draft"),
                            ("active", "Active"),
                            ("completed", "Completed"),
                            ("archived", "Archived"),
                        ],
                        max_length=9,
                        null=True,
                    ),
                ),
                (
                    "to_status",
                    models.CharField(
                        choices=[
                            ("draft", "Draft"),
                            ("active", "Active"),
                            ("completed", "Completed"),
                            ("archived", "Archived"),
                        ],
                        max_length=9,
                    ),
                ),
                ("source_version", models.PositiveBigIntegerField(editable=False)),
                (
                    "occurred_at",
                    models.DateTimeField(default=timezone.now, editable=False),
                ),
                ("reason", models.CharField(blank=True, max_length=500)),
                (
                    "competition",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="lifecycle_events",
                        to="competitions.competition",
                    ),
                ),
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="competition_lifecycle_events",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ["source_version"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("competition", "source_version"),
                        name="competition_lifecycle_version_unique",
                    ),
                    models.CheckConstraint(
                        condition=(
                            models.Q(
                                from_status__isnull=True,
                                to_status="draft",
                                source_version=1,
                            )
                            | (
                                models.Q(
                                    from_status__isnull=False, source_version__gt=1
                                )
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
                ],
            },
        ),
    ]

# SPDX-License-Identifier: AGPL-3.0-only

import uuid

from django.conf import settings
from django.db import migrations, models
from django.utils import timezone


class Migration(migrations.Migration):
    dependencies = [
        ("competitions", "0004_competitionrevision_sportingpolicy"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="CompetitionImport",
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
                ("source_version", models.PositiveBigIntegerField(editable=False)),
                ("source_format", models.CharField(max_length=40, editable=False)),
                ("source_sha256", models.CharField(max_length=64, editable=False)),
                ("evidence", models.JSONField(editable=False)),
                (
                    "created_at",
                    models.DateTimeField(default=timezone.now, editable=False),
                ),
                (
                    "competition",
                    models.ForeignKey(
                        on_delete=models.CASCADE,
                        related_name="imports",
                        to="competitions.competition",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=models.PROTECT,
                        related_name="created_competition_imports",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ["-source_version"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("competition", "source_version"),
                        name="competition_import_source_unique",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(source_version__gte=2),
                        name="competition_import_version_positive",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            source_format__in=[
                                "fds-json-v1",
                                "fantacalcio-calendar-xlsx-v1",
                            ]
                        ),
                        name="competition_import_format_valid",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(source_sha256__regex=r"^[0-9a-f]{64}$"),
                        name="competition_import_digest_valid",
                    ),
                ],
            },
        ),
    ]

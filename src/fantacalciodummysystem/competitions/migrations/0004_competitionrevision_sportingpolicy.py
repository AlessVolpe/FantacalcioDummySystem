# SPDX-License-Identifier: AGPL-3.0-only

import uuid

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.db import migrations, models
from django.utils import timezone

MAX_U32 = 4294967295

# Reject ordinary UPDATE/DELETE, including no-op updates. TRUNCATE/DDL and
# privileged trigger disabling are intentionally outside this boundary.
FORWARD_SQL = """
ALTER TABLE competitions_competitionsportingpolicy
    ADD CONSTRAINT sporting_policy_criteria_valid CHECK (
        array_ndims(ranking_criteria) = 1
        AND array_lower(ranking_criteria, 1) = 1
        AND cardinality(ranking_criteria) BETWEEN 1 AND 6
        AND array_position(ranking_criteria, NULL) IS NULL
        AND ranking_criteria <@ ARRAY[
            'championship_points', 'fantasy_total', 'goal_difference',
            'goals_for', 'goals_against', 'head_to_head'
        ]::varchar[]
        AND 'championship_points' = ANY(ranking_criteria)
        AND cardinality(array_positions(ranking_criteria, 'championship_points')) <= 1
        AND cardinality(array_positions(ranking_criteria, 'fantasy_total')) <= 1
        AND cardinality(array_positions(ranking_criteria, 'goal_difference')) <= 1
        AND cardinality(array_positions(ranking_criteria, 'goals_for')) <= 1
        AND cardinality(array_positions(ranking_criteria, 'goals_against')) <= 1
        AND cardinality(array_positions(ranking_criteria, 'head_to_head')) <= 1
    ),
    ADD CONSTRAINT sporting_policy_native_reference_valid CHECK (
        origin <> 'native_reference' OR (
            win_points = 3 AND draw_points = 1 AND loss_points = 0
            AND ranking_criteria = ARRAY[
                'championship_points', 'fantasy_total', 'goal_difference'
            ]::varchar[]
        )
    );

ALTER TABLE competitions_competitionrevision
    ADD CONSTRAINT competition_revision_snapshot_header CHECK ((
        jsonb_typeof(snapshot) = 'object'
        AND snapshot->'format_version' = to_jsonb(format_version)
        AND snapshot->'competition'->>'uuid' = competition_id::text
    ) IS TRUE);

CREATE FUNCTION fds_reject_revision_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Competition revisions are immutable'
        USING ERRCODE = '23514';
END;
$$;

CREATE TRIGGER fds_reject_revision_mutation
    BEFORE UPDATE OR DELETE ON competitions_competitionrevision
    FOR EACH ROW EXECUTE FUNCTION fds_reject_revision_mutation();
"""

REVERSE_SQL = """
DROP TRIGGER fds_reject_revision_mutation ON competitions_competitionrevision;
DROP FUNCTION fds_reject_revision_mutation();
ALTER TABLE competitions_competitionrevision
    DROP CONSTRAINT competition_revision_snapshot_header;
ALTER TABLE competitions_competitionsportingpolicy
    DROP CONSTRAINT sporting_policy_native_reference_valid,
    DROP CONSTRAINT sporting_policy_criteria_valid;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("competitions", "0003_score_competitionrules"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="CompetitionSportingPolicy",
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
                    "competition",
                    models.OneToOneField(
                        on_delete=models.CASCADE,
                        related_name="sporting_policy",
                        to="competitions.competition",
                    ),
                ),
                (
                    "format_version",
                    models.PositiveSmallIntegerField(default=1, editable=False),
                ),
                ("origin", models.CharField(max_length=16)),
                ("win_points", models.PositiveBigIntegerField()),
                ("draw_points", models.PositiveBigIntegerField()),
                ("loss_points", models.PositiveBigIntegerField()),
                (
                    "ranking_criteria",
                    ArrayField(models.CharField(max_length=32), size=6),
                ),
                (
                    "updated_at",
                    models.DateTimeField(default=timezone.now, editable=False),
                ),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(format_version=1),
                        name="sporting_policy_format_v1",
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
                ],
            },
        ),
        migrations.CreateModel(
            name="CompetitionRevision",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        primary_key=True,
                        default=uuid.uuid4,
                        editable=False,
                        serialize=False,
                    ),
                ),
                (
                    "competition",
                    models.ForeignKey(
                        on_delete=models.PROTECT,
                        related_name="revisions",
                        to="competitions.competition",
                    ),
                ),
                ("revision_number", models.PositiveBigIntegerField(editable=False)),
                ("source_version", models.PositiveBigIntegerField(editable=False)),
                (
                    "format_version",
                    models.PositiveSmallIntegerField(default=1, editable=False),
                ),
                ("snapshot", models.JSONField(editable=False)),
                ("content_sha256", models.CharField(max_length=64, editable=False)),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=models.PROTECT,
                        related_name="created_competition_revisions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "created_at",
                    models.DateTimeField(default=timezone.now, editable=False),
                ),
                ("reason", models.CharField(max_length=500, blank=True)),
            ],
            options={
                "ordering": ["-revision_number"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=["competition", "revision_number"],
                        name="competition_revision_number_unique",
                    ),
                    models.UniqueConstraint(
                        fields=["competition", "source_version"],
                        name="competition_revision_source_unique",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            revision_number__gte=1, source_version__gte=1
                        ),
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
                ],
            },
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]

# SPDX-License-Identifier: AGPL-3.0-only

from django.apps.registry import Apps
from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.utils import timezone

# Frozen migration constants; do not import application models or validators.
MAX_U32 = 4294967295
MAX_MATCHDAYS = 38
MAX_REASON_LENGTH = 500
RULE_FORMAT_VERSION = 1
CRD_DEFAULT_PRESET = "crd-default-v3.1.4"
SCORE_CHOICES = [("FINAL", "Final"), ("PENDING", "Pending")]

FORWARD_SQL = """
ALTER TABLE competitions_score
    ADD CONSTRAINT score_round_competition_fk
        FOREIGN KEY (competition_id, round_id)
        REFERENCES competitions_round (competition_id, id),
    ADD CONSTRAINT score_team_competition_fk
        FOREIGN KEY (competition_id, team_id)
        REFERENCES competitions_team (competition_id, id);

ALTER TABLE competitions_competitionrules
    ADD CONSTRAINT rules_thresholds_valid CHECK (
        array_ndims(goal_thresholds_tenths) = 1
        AND array_lower(goal_thresholds_tenths, 1) = 1
        AND cardinality(goal_thresholds_tenths) = 8
        AND array_position(goal_thresholds_tenths, NULL) IS NULL
        AND goal_thresholds_tenths[1] = 660
        AND goal_thresholds_tenths[1] < goal_thresholds_tenths[2]
        AND goal_thresholds_tenths[2] < goal_thresholds_tenths[3]
        AND goal_thresholds_tenths[3] < goal_thresholds_tenths[4]
        AND goal_thresholds_tenths[4] < goal_thresholds_tenths[5]
        AND goal_thresholds_tenths[5] < goal_thresholds_tenths[6]
        AND goal_thresholds_tenths[6] < goal_thresholds_tenths[7]
        AND goal_thresholds_tenths[7] < goal_thresholds_tenths[8]
        AND goal_thresholds_tenths[8] <= 4294967295
    );
"""

REVERSE_SQL = """
ALTER TABLE competitions_competitionrules DROP CONSTRAINT rules_thresholds_valid;
ALTER TABLE competitions_score DROP CONSTRAINT score_round_competition_fk,
    DROP CONSTRAINT score_team_competition_fk;
"""


def initialize_pending(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    # Existing calendars are preserved. No historical observation is invented.
    alias = schema_editor.connection.alias
    Competition = apps.get_model("competitions", "Competition")
    Team = apps.get_model("competitions", "Team")
    Round = apps.get_model("competitions", "Round")
    Score = apps.get_model("competitions", "Score")
    for competition_id in (
        Competition.objects.using(alias).values_list("id", flat=True).iterator()
    ):
        teams = list(
            Team.objects.using(alias)
            .filter(competition_id=competition_id)
            .values_list("id", flat=True)
        )
        rounds = list(
            Round.objects.using(alias)
            .filter(competition_id=competition_id)
            .values_list("id", flat=True)
        )
        Score.objects.using(alias).bulk_create(
            [
                Score(
                    competition_id=competition_id,
                    round_id=round_id,
                    team_id=team_id,
                    points_tenths=0,
                    status="PENDING",
                )
                for round_id in rounds
                for team_id in teams
            ],
            batch_size=760,
        )


class Migration(migrations.Migration):
    dependencies = [("competitions", "0002_team_round_fixture")]
    operations = [
        migrations.AddField(
            model_name="competition",
            name="score_basis_confirmed",
            field=models.BooleanField(default=False),
        ),
        migrations.CreateModel(
            name="Score",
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
                    models.ForeignKey(
                        to="competitions.competition",
                        on_delete=models.CASCADE,
                        related_name="scores",
                    ),
                ),
                (
                    "round",
                    models.ForeignKey(
                        to="competitions.round",
                        on_delete=models.CASCADE,
                        related_name="scores",
                    ),
                ),
                (
                    "team",
                    models.ForeignKey(
                        to="competitions.team",
                        on_delete=models.RESTRICT,
                        related_name="scores",
                    ),
                ),
                ("points_tenths", models.PositiveBigIntegerField(default=0)),
                (
                    "status",
                    models.CharField(
                        max_length=7, choices=SCORE_CHOICES, default="PENDING"
                    ),
                ),
                (
                    "updated_at",
                    models.DateTimeField(default=timezone.now, editable=False),
                ),
            ],
            options={
                "ordering": ["round_id", "team_id"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=["round", "team"], name="score_round_team_unique"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(points_tenths__lte=MAX_U32),
                        name="score_points_u32",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(status="FINAL")
                        | models.Q(status="PENDING", points_tenths=0),
                        name="score_status_valid",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="CompetitionRules",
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
                        to="competitions.competition",
                        on_delete=models.CASCADE,
                        related_name="rules",
                    ),
                ),
                (
                    "format_version",
                    models.PositiveSmallIntegerField(
                        default=RULE_FORMAT_VERSION, editable=False
                    ),
                ),
                ("preset", models.CharField(max_length=32, blank=True)),
                (
                    "goal_thresholds_tenths",
                    ArrayField(models.PositiveBigIntegerField(), size=8),
                ),
                ("post_eighth_step_tenths", models.PositiveBigIntegerField()),
                ("limit_victory_enabled", models.BooleanField()),
                ("limit_victory_max_gap_tenths", models.PositiveBigIntegerField()),
                ("limit_victory_include_subthreshold", models.BooleanField()),
                ("limit_draw_enabled", models.BooleanField()),
                ("limit_draw_min_gap_tenths", models.PositiveBigIntegerField()),
                ("limit_draw_include_subthreshold", models.BooleanField()),
                ("home_advantage_enabled", models.BooleanField()),
                ("home_advantage_tenths", models.PositiveBigIntegerField()),
                ("home_advantage_exclude_final_cycle", models.BooleanField()),
                (
                    "updated_at",
                    models.DateTimeField(default=timezone.now, editable=False),
                ),
            ],
            options={
                "constraints": [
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
                ],
            },
        ),
        migrations.CreateModel(
            name="ScoreCorrection",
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
                    models.ForeignKey(
                        to="competitions.competition",
                        on_delete=models.CASCADE,
                        related_name="score_corrections",
                    ),
                ),
                (
                    "actor",
                    models.ForeignKey(
                        to=settings.AUTH_USER_MODEL,
                        on_delete=models.PROTECT,
                        related_name="score_corrections",
                    ),
                ),
                ("team_id", models.UUIDField(editable=False)),
                ("serie_a_matchday", models.PositiveSmallIntegerField(editable=False)),
                ("old_points_tenths", models.PositiveBigIntegerField(editable=False)),
                ("new_points_tenths", models.PositiveBigIntegerField(editable=False)),
                (
                    "new_status",
                    models.CharField(
                        max_length=7, choices=SCORE_CHOICES, editable=False
                    ),
                ),
                ("reason", models.CharField(max_length=MAX_REASON_LENGTH)),
                ("source_version", models.PositiveBigIntegerField(editable=False)),
                (
                    "occurred_at",
                    models.DateTimeField(default=timezone.now, editable=False),
                ),
            ],
            options={
                "ordering": ["source_version", "serie_a_matchday", "team_id"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=[
                            "competition",
                            "source_version",
                            "team_id",
                            "serie_a_matchday",
                        ],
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
                        condition=models.Q(new_status="FINAL")
                        & ~models.Q(old_points_tenths=models.F("new_points_tenths"))
                        | models.Q(new_status="PENDING", new_points_tenths=0),
                        name="score_correction_change_valid",
                    ),
                ],
            },
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
        migrations.RunPython(initialize_pending, migrations.RunPython.noop),
    ]

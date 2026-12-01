# SPDX-License-Identifier: AGPL-3.0-only

import uuid

import django.db.models.deletion
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import migrations, models
from django.db.models.lookups import LessThanOrEqual
from django.utils import timezone

# Ordinary Django FKs remain in migration state. These extra constraints bind
# all three fixture references to the same competition. The participation
# table is derived from fixtures, not independently writable source data.
FORWARD_SQL = """
ALTER TABLE competitions_fixture
    ADD CONSTRAINT fixture_round_competition_fk
        FOREIGN KEY (competition_id, round_id)
        REFERENCES competitions_round (competition_id, id),
    ADD CONSTRAINT fixture_home_competition_fk
        FOREIGN KEY (competition_id, home_team_id)
        REFERENCES competitions_team (competition_id, id),
    ADD CONSTRAINT fixture_away_competition_fk
        FOREIGN KEY (competition_id, away_team_id)
        REFERENCES competitions_team (competition_id, id);

ALTER TABLE competitions_fixtureparticipation
    ADD CONSTRAINT fixture_participation_fixture_fk
        FOREIGN KEY (fixture_id) REFERENCES competitions_fixture (id)
        ON DELETE CASCADE;

CREATE FUNCTION fds_guard_fixture_participation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF pg_trigger_depth() < 2 THEN
        RAISE EXCEPTION 'Fixture participation is derived data'
            USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER fds_guard_fixture_participation
    BEFORE INSERT OR UPDATE OR DELETE ON competitions_fixtureparticipation
    FOR EACH ROW EXECUTE FUNCTION fds_guard_fixture_participation();

CREATE FUNCTION fds_sync_fixture_participation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF OLD.id = NEW.id AND OLD.round_id = NEW.round_id
           AND OLD.home_team_id = NEW.home_team_id
           AND OLD.away_team_id = NEW.away_team_id THEN
            RETURN NEW;
        END IF;
        DELETE FROM competitions_fixtureparticipation WHERE fixture_id = OLD.id;
    END IF;
    INSERT INTO competitions_fixtureparticipation (fixture_id, round_id, team_id, role)
        VALUES (NEW.id, NEW.round_id, NEW.home_team_id, 'home'),
               (NEW.id, NEW.round_id, NEW.away_team_id, 'away');
    RETURN NEW;
END;
$$;

CREATE TRIGGER fds_sync_fixture_participation
    AFTER INSERT OR UPDATE ON competitions_fixture
    FOR EACH ROW EXECUTE FUNCTION fds_sync_fixture_participation();
"""

REVERSE_SQL = """
DROP TRIGGER fds_sync_fixture_participation ON competitions_fixture;
DROP FUNCTION fds_sync_fixture_participation();
DROP TRIGGER fds_guard_fixture_participation ON competitions_fixtureparticipation;
DROP FUNCTION fds_guard_fixture_participation();
ALTER TABLE competitions_fixtureparticipation
    DROP CONSTRAINT fixture_participation_fixture_fk;
ALTER TABLE competitions_fixture
    DROP CONSTRAINT fixture_round_competition_fk,
    DROP CONSTRAINT fixture_home_competition_fk,
    DROP CONSTRAINT fixture_away_competition_fk;
"""


class Migration(migrations.Migration):
    dependencies = [("competitions", "0001_initial")]
    operations = [
        migrations.CreateModel(
            name="Team",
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
                ("name", models.CharField(max_length=255)),
                (
                    "created_at",
                    models.DateTimeField(default=timezone.now, editable=False),
                ),
                (
                    "updated_at",
                    models.DateTimeField(default=timezone.now, editable=False),
                ),
                (
                    "competition",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="teams",
                        to="competitions.competition",
                    ),
                ),
            ],
            options={
                "ordering": ["created_at", "id"],
                "constraints": [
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
                            255,
                        ),
                        name="team_name_utf8_bytes",
                    ),
                    models.UniqueConstraint(
                        fields=("competition", "id"), name="team_competition_id_unique"
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="Round",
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
                    "league_ordinal",
                    models.PositiveSmallIntegerField(
                        validators=[MinValueValidator(1), MaxValueValidator(38)]
                    ),
                ),
                (
                    "serie_a_matchday",
                    models.PositiveSmallIntegerField(
                        validators=[MinValueValidator(1), MaxValueValidator(38)]
                    ),
                ),
                (
                    "competition",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="rounds",
                        to="competitions.competition",
                    ),
                ),
            ],
            options={
                "ordering": ["league_ordinal"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("competition", "id"), name="round_competition_id_unique"
                    ),
                    models.UniqueConstraint(
                        fields=("competition", "league_ordinal"),
                        name="round_competition_ordinal_unique",
                    ),
                    models.UniqueConstraint(
                        fields=("competition", "serie_a_matchday"),
                        name="round_competition_matchday_unique",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            league_ordinal__gte=1, league_ordinal__lte=38
                        ),
                        name="round_ordinal_range",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            serie_a_matchday__gte=1, serie_a_matchday__lte=38
                        ),
                        name="round_matchday_range",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="Fixture",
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
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="fixtures",
                        to="competitions.competition",
                    ),
                ),
                (
                    "round",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="fixtures",
                        to="competitions.round",
                    ),
                ),
                (
                    "home_team",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="home_fixtures",
                        to="competitions.team",
                    ),
                ),
                (
                    "away_team",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="away_fixtures",
                        to="competitions.team",
                    ),
                ),
            ],
            options={
                "ordering": ["round_id", "home_team_id", "away_team_id"],
                "constraints": [
                    models.CheckConstraint(
                        condition=~models.Q(home_team=models.F("away_team")),
                        name="fixture_distinct_teams",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="FixtureParticipation",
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
                ("fixture_id", models.PositiveBigIntegerField(editable=False)),
                ("round_id", models.PositiveBigIntegerField(editable=False)),
                ("team_id", models.UUIDField(editable=False)),
                ("role", models.CharField(editable=False, max_length=4)),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=("round_id", "team_id"),
                        name="fixture_participation_round_team_unique",
                    ),
                    models.UniqueConstraint(
                        fields=("fixture_id", "role"),
                        name="fixture_participation_role_unique",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(role__in=["home", "away"]),
                        name="fixture_participation_role_valid",
                    ),
                ],
            },
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]

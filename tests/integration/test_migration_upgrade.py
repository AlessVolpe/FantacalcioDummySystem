# SPDX-License-Identifier: AGPL-3.0-only

"""Exercise forward-only migrations without touching existing public tables."""

from secrets import token_hex, token_urlsafe
from uuid import UUID, uuid4

import pytest
from django.contrib.auth.hashers import make_password
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from fantacalciodummysystem.accounts.models import User
from fantacalciodummysystem.competitions.calendar_validation import (
    FixtureInput,
    RoundInput,
)
from fantacalciodummysystem.competitions.models import (
    Competition,
    CompetitionImport,
    CompetitionLifecycleEvent,
    CompetitionRevision,
    CompetitionSportingPolicy,
    Score,
)
from fantacalciodummysystem.competitions.rules import get_rules, select_rule_preset
from fantacalciodummysystem.competitions.scores import (
    confirm_score_basis,
    update_scores,
)
from fantacalciodummysystem.competitions.scoring_validation import (
    CRD_DEFAULT_PRESET,
    ScoreInput,
    ScoreStatus,
)
from fantacalciodummysystem.competitions.snapshot_serialization import (
    build_snapshot,
    snapshot_digest,
)
from fantacalciodummysystem.competitions.validators import CompetitionMetadata
from scripts.integration_guard import EXPECTED_TABLES

pytestmark = [pytest.mark.integration, pytest.mark.django_db(transaction=True)]


def test_fresh_schema_and_forward_identity_upgrade() -> None:
    # The session fixture has already checked the dedicated DB and its role.
    # Use transactional PostgreSQL DDL and a private search_path. Even if a
    # test assertion fails, atomic rolls back the schema and all its data.
    schema = connection.ops.quote_name("fds_upgrade_" + token_hex(8))
    identity = uuid4()
    password = token_urlsafe(32)
    encoded = make_password(password)
    verified = timezone.now()
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(f"CREATE SCHEMA {schema}")
            cursor.execute(f"SET LOCAL search_path TO {schema}")
        assert connection.introspection.table_names() == []
        executor = MigrationExecutor(connection)
        initial = [("accounts", "0001_initial")]
        executor.migrate(initial)
        old_apps = executor.loader.project_state(initial).apps
        historical = old_apps.get_model("accounts", "User")
        historical.objects.create(
            id=identity,
            email="upgrade@example.com",
            password=encoded,
            display_name="Preexisting identity",
            email_verified_at=verified,
            is_active=True,
            is_staff=False,
        )
        # Instantiate a fresh executor so its applied-migration cache is current.
        executor = MigrationExecutor(connection)
        targets = executor.loader.graph.leaf_nodes()
        assert executor.migration_plan(targets)
        # First reach the complete v0.2.0 account-only schema.
        backend_targets = [target for target in targets if target[0] != "competitions"]
        executor.migrate(backend_targets)
        before = User.objects.get(pk=identity)
        assert "competitions_competition" not in connection.introspection.table_names()
        executor = MigrationExecutor(connection)
        assert executor.migration_plan(targets)
        pr1_targets = [*backend_targets, ("competitions", "0001_initial")]
        executor.migrate(pr1_targets)
        pr1_apps = executor.loader.project_state(pr1_targets).apps
        competition_id = uuid4()
        pr1_apps.get_model("competitions", "Competition").objects.create(
            id=competition_id,
            owner_id=identity,
            name="Existing league",
            season_start_year=2026,
        )
        event_id = (
            pr1_apps.get_model("competitions", "CompetitionLifecycleEvent")
            .objects.create(
                competition_id=competition_id,
                actor_id=identity,
                to_status="draft",
                source_version=1,
            )
            .pk
        )
        assert "competitions_team" not in connection.introspection.table_names()
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        executor = MigrationExecutor(connection)
        assert executor.migration_plan(targets)
        pr2_targets = [*backend_targets, ("competitions", "0002_team_round_fixture")]
        executor.migrate(pr2_targets)
        pr2_apps = executor.loader.project_state(pr2_targets).apps
        historical_team = pr2_apps.get_model("competitions", "Team")
        team_a, team_b = uuid4(), uuid4()
        for team_id in (team_a, team_b):
            historical_team.objects.create(
                id=team_id, competition_id=competition_id, name="Team"
            )
        round_id = (
            pr2_apps.get_model("competitions", "Round")
            .objects.create(
                competition_id=competition_id,
                league_ordinal=1,
                serie_a_matchday=4,
            )
            .pk
        )
        pr2_apps.get_model("competitions", "Fixture").objects.create(
            competition_id=competition_id,
            round_id=round_id,
            home_team_id=team_a,
            away_team_id=team_b,
        )
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        executor = MigrationExecutor(connection)
        pr3_targets = [
            *backend_targets,
            ("competitions", "0003_score_competitionrules"),
        ]
        executor.migrate(pr3_targets)
        preserved = Competition.objects.get(pk=competition_id)
        assert not preserved.score_basis_confirmed
        assert set(
            Score.objects.filter(competition=preserved).values_list(
                "team_id", "points_tenths", "status"
            )
        ) == {
            (team_a, 0, "PENDING"),
            (team_b, 0, "PENDING"),
        }
        assert preserved.owner_id == identity
        assert preserved.name == "Existing league"
        assert preserved.source_version == 1
        assert (
            CompetitionLifecycleEvent.objects.get(competition=preserved).pk == event_id
        )
        rules_before = select_rule_preset(
            actor_id=identity,
            competition_id=competition_id,
            expected_source_version=1,
            preset=CRD_DEFAULT_PRESET,
        )
        confirmed = confirm_score_basis(
            actor_id=identity,
            competition_id=competition_id,
            expected_source_version=rules_before.source_version,
        )
        score_id = Score.objects.get(competition_id=competition_id, team_id=team_a).id
        updated = update_scores(
            actor_id=identity,
            competition_id=competition_id,
            expected_source_version=confirmed.source_version,
            scores=(ScoreInput(team_a, 4, 665, ScoreStatus.FINAL),),
        )
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        executor = MigrationExecutor(connection)
        pr4_targets = [
            *backend_targets,
            ("competitions", "0004_competitionrevision_sportingpolicy"),
        ]
        executor.migrate(pr4_targets)
        assert not CompetitionRevision.objects.filter(
            competition_id=competition_id
        ).exists()
        assert (
            "competitions_competitionimport"
            not in connection.introspection.table_names()
        )
        snapshot = build_snapshot(
            competition_id=competition_id,
            metadata=CompetitionMetadata("Existing league", 2026),
            teams=((team_a, "Team"), (team_b, "Team")),
            rounds=(RoundInput(1, 4, (FixtureInput(team_a, team_b),)),),
            scores=(
                ScoreInput(team_a, 4, 665, ScoreStatus.FINAL),
                ScoreInput(team_b, 4, 0, ScoreStatus.PENDING),
            ),
            rules=rules_before.configuration,
            rules_format_version=rules_before.format_version,
            preset=rules_before.preset,
            score_basis_confirmed=True,
            policy=None,
        )
        # Construct the historical v1 row without the new import table.
        old_digest = snapshot_digest(snapshot)
        historical_revision = CompetitionRevision.objects.create(
            competition_id=competition_id,
            revision_number=1,
            source_version=updated.source_version,
            snapshot=snapshot,
            content_sha256=old_digest,
            created_by_id=identity,
        )
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        executor = MigrationExecutor(connection)
        assert executor.migration_plan(targets)
        executor.migrate(targets)
        preserved = Competition.objects.get(pk=competition_id)
        historical_revision.refresh_from_db()
        assert historical_revision.snapshot == snapshot
        assert historical_revision.content_sha256 == old_digest
        assert preserved.source_version == updated.source_version
        assert preserved.score_basis_confirmed
        score = Score.objects.get(pk=score_id)
        assert score.points_tenths == 665 and score.status == ScoreStatus.FINAL
        rules_after = get_rules(actor_id=identity, competition_id=competition_id)
        assert rules_after is not None
        assert rules_after.configuration == rules_before.configuration
        assert rules_after.preset == rules_before.preset
        assert CompetitionRevision.objects.filter(competition=preserved).count() == 1
        assert not CompetitionSportingPolicy.objects.filter(
            competition=preserved
        ).exists()
        assert not CompetitionImport.objects.filter(competition=preserved).exists()
        user = User.objects.get(pk=identity)
        assert user.session_generation == before.session_generation
        assert user.email == "upgrade@example.com"
        assert user.display_name == "Preexisting identity"
        assert user.email_verified_at == verified
        assert user.password == encoded
        assert user.check_password(password)
        assert user.is_active and not user.is_staff and not user.is_superuser
        assert isinstance(user.session_generation, UUID)
        tables = connection.introspection.table_names()
        assert "accounts_accounttoken" in tables
        assert "accounts_auththrottle" in tables
        assert "django_session" in tables
        assert "auth_user" not in tables
        assert "competitions_competition" in tables
        assert "competitions_competitionlifecycleevent" in tables
        assert {
            "competitions_team",
            "competitions_round",
            "competitions_fixture",
            "competitions_fixtureparticipation",
            "competitions_competitionrules",
            "competitions_score",
            "competitions_scorecorrection",
            "competitions_competitionrevision",
            "competitions_competitionsportingpolicy",
            "competitions_competitionimport",
        } <= set(tables)
        executor = MigrationExecutor(connection)
        assert executor.migration_plan(targets) == []
        executor.migrate(targets)
        assert (
            User.objects.get(pk=identity).session_generation == user.session_generation
        )
        transaction.set_rollback(True)
    # SET LOCAL and schema creation were rolled back together.
    assert not User.objects.filter(pk=identity).exists()


def test_fresh_migration_graph_is_complete_and_idempotent() -> None:
    # Fresh installation is distinct from the staged forward upgrade above.
    # All DDL remains within the guarded DB, in a rolled-back private schema.
    schema = connection.ops.quote_name("fds_fresh_" + token_hex(8))
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(f"CREATE SCHEMA {schema}")
            cursor.execute(f"SET LOCAL search_path TO {schema}")
        assert connection.introspection.table_names() == []
        executor = MigrationExecutor(connection)
        targets = executor.loader.graph.leaf_nodes()
        assert executor.migration_plan(targets)
        executor.migrate(targets)
        assert set(connection.introspection.table_names()) == EXPECTED_TABLES
        assert not User.objects.exists()
        assert not Competition.objects.exists()
        executor = MigrationExecutor(connection)
        assert executor.migration_plan(targets) == []
        executor.migrate(targets)
        assert set(connection.introspection.table_names()) == EXPECTED_TABLES
        transaction.set_rollback(True)

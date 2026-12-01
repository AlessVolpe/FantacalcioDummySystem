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
from fantacalciodummysystem.competitions.models import (
    Competition,
    CompetitionLifecycleEvent,
)
from fantacalciodummysystem.competitions.services import create_competition
from fantacalciodummysystem.competitions.validators import CompetitionMetadata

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
        competition = create_competition(
            actor_id=identity, metadata=CompetitionMetadata("Existing league", 2026)
        )
        event_id = CompetitionLifecycleEvent.objects.get(competition=competition).pk
        assert "competitions_team" not in connection.introspection.table_names()
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        executor = MigrationExecutor(connection)
        assert executor.migration_plan(targets)
        executor.migrate(targets)
        preserved = Competition.objects.get(pk=competition.id)
        assert preserved.owner_id == identity
        assert preserved.name == competition.name
        assert preserved.source_version == 1
        assert (
            CompetitionLifecycleEvent.objects.get(competition=preserved).pk == event_id
        )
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

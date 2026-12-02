# SPDX-License-Identifier: AGPL-3.0-only

import os
from collections.abc import Iterator

import psycopg
import pytest
from django.conf import settings
from django.core.management import call_command
from django.db import connection, connections
from pytest_django import DjangoDbBlocker

from scripts.integration_guard import (
    validate_empty,
    validate_identity,
    validate_lock,
    validate_marker,
    validate_profile,
    validate_tables,
)


@pytest.fixture(scope="session")
def django_db_setup(django_db_blocker: DjangoDbBlocker) -> Iterator[None]:
    """Use the marked pre-provisioned DB; never CREATE or DROP a database."""
    validate_profile(settings.SETTINGS_MODULE, connection.vendor)
    config = settings.DATABASES["default"]
    validate_identity(
        config["NAME"],
        config["USER"],
        os.environ.get("FDS_DEV_DB_NAME"),
        os.environ.get("FDS_DEV_DB_USER"),
    )
    with psycopg.connect(
        dbname=config["NAME"],
        user=config["USER"],
        password=config["PASSWORD"],
        host=config["HOST"],
        port=config["PORT"],
        autocommit=True,
        connect_timeout=5,
    ) as guard:
        row = guard.execute(
            """
            SELECT d.datname, r.rolname, shobj_description(d.oid, 'pg_database'),
                   d.datdba = r.oid,
                   NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole
                        OR r.rolreplication OR r.rolbypassrls),
                   NOT EXISTS (SELECT 1 FROM pg_auth_members WHERE member = r.oid)
              FROM pg_database d CROSS JOIN pg_roles r
             WHERE d.datname = current_database() AND r.rolname = current_user
            """
        ).fetchone()
        validate_marker(row, config["NAME"], config["USER"])
        # Session-level lock lives on a separate connection, even if Django closes
        # its own connections between transactional tests.
        validate_lock(guard.execute("SELECT pg_try_advisory_lock(15603371)").fetchone())
        with django_db_blocker.unblock():
            tables = set(connection.introspection.table_names())
            validate_tables(tables)
            with connection.cursor() as cursor:
                for table in (
                    "accounts_user",
                    "accounts_accounttoken",
                    "accounts_auththrottle",
                    "competitions_competition",
                    "competitions_competitionlifecycleevent",
                    "competitions_fixture",
                    "competitions_fixtureparticipation",
                    "competitions_competitionrules",
                    "competitions_competitionrevision",
                    "competitions_competitionsportingpolicy",
                    "competitions_competitionimport",
                    "competitions_score",
                    "competitions_scorecorrection",
                    "competitions_round",
                    "competitions_team",
                    "auth_group",
                    "django_admin_log",
                    "django_session",
                ):
                    if table in tables:
                        quoted_table = connection.ops.quote_name(table)
                        cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {quoted_table})")
                        validate_empty(cursor.fetchone())
            call_command("makemigrations", check=True, dry_run=True, verbosity=0)
            call_command("migrate", interactive=False, verbosity=0)
        try:
            yield
        finally:
            connections.close_all()

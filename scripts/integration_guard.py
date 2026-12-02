# SPDX-License-Identifier: AGPL-3.0-only

"""Pure checks used by the guarded PostgreSQL integration fixture."""

from scripts.provision_test_database import TEST_DATABASE_MARKER

TEST_SETTINGS = "fantacalciodummysystem.config.settings.testing"
# Only the current application schema is permitted in the dedicated database.
EXPECTED_TABLES = {
    "accounts_accounttoken",
    "accounts_auththrottle",
    "accounts_user",
    "accounts_user_groups",
    "accounts_user_user_permissions",
    "auth_group",
    "auth_group_permissions",
    "auth_permission",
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
    "django_admin_log",
    "django_content_type",
    "django_migrations",
    "django_session",
}


class UnsafeTestDatabase(RuntimeError):
    """An integration target failed a required safety check."""


def validate_profile(settings_module: str | None, vendor: str) -> None:
    if settings_module != TEST_SETTINGS or vendor != "postgresql":
        raise UnsafeTestDatabase(
            "Integration tests require PostgreSQL testing settings"
        )


def validate_identity(
    name: str, user: str, dev_name: str | None, dev_user: str | None
) -> None:
    if name == dev_name or user == dev_user:
        raise UnsafeTestDatabase("Testing and development identities must be distinct")


def validate_marker(row: object, name: str, user: str) -> None:
    if row != (name, user, TEST_DATABASE_MARKER, True, True, True):
        raise UnsafeTestDatabase(
            "Refusing an unmarked database or an unsafe testing role"
        )


def validate_lock(row: object) -> None:
    if row != (True,):
        raise UnsafeTestDatabase(
            "Another integration test session is using this database"
        )


def validate_tables(tables: set[str]) -> None:
    if not tables <= EXPECTED_TABLES:
        raise UnsafeTestDatabase("Unexpected tables in the dedicated testing database")


def validate_empty(row: object) -> None:
    if row != (False,):
        raise UnsafeTestDatabase("Dedicated testing database contains existing data")

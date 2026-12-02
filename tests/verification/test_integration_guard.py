# SPDX-License-Identifier: AGPL-3.0-only

import pytest

from scripts.integration_guard import (
    EXPECTED_TABLES,
    TEST_SETTINGS,
    UnsafeTestDatabase,
    validate_empty,
    validate_identity,
    validate_lock,
    validate_marker,
    validate_profile,
    validate_tables,
)
from scripts.provision_test_database import TEST_DATABASE_MARKER


@pytest.mark.parametrize(
    ("module", "vendor"),
    [(None, "postgresql"), ("production", "postgresql"), (TEST_SETTINGS, "sqlite")],
)
def test_rejects_wrong_profile(module: str | None, vendor: str) -> None:
    with pytest.raises(UnsafeTestDatabase, match="testing settings"):
        validate_profile(module, vendor)


@pytest.mark.parametrize(
    ("dev_name", "dev_user"), [("test_db", "dev_role"), ("dev_db", "test_role")]
)
def test_rejects_shared_development_identity(dev_name: str, dev_user: str) -> None:
    with pytest.raises(UnsafeTestDatabase, match="distinct"):
        validate_identity("test_db", "test_role", dev_name, dev_user)


@pytest.mark.parametrize(
    "row",
    [
        None,
        ("other_db", "test_role", TEST_DATABASE_MARKER, True, True, True),
        ("test_db", "other_role", TEST_DATABASE_MARKER, True, True, True),
        ("test_db", "test_role", None, True, True, True),
        ("test_db", "test_role", TEST_DATABASE_MARKER, False, True, True),
        ("test_db", "test_role", TEST_DATABASE_MARKER, True, False, True),
        ("test_db", "test_role", TEST_DATABASE_MARKER, True, True, False),
    ],
)
def test_rejects_invalid_marker_or_role(row: object) -> None:
    with pytest.raises(UnsafeTestDatabase, match="unsafe testing role"):
        validate_marker(row, "test_db", "test_role")


@pytest.mark.parametrize("row", [None, (False,)])
def test_rejects_unavailable_lock(row: object) -> None:
    with pytest.raises(UnsafeTestDatabase, match="Another integration test"):
        validate_lock(row)


@pytest.mark.parametrize("row", [None, (True,)])
def test_rejects_populated_table(row: object) -> None:
    with pytest.raises(UnsafeTestDatabase, match="existing data"):
        validate_empty(row)


def test_rejects_unexpected_table() -> None:
    with pytest.raises(UnsafeTestDatabase, match="Unexpected tables"):
        validate_tables(EXPECTED_TABLES | {"unrelated_data"})


def test_accepts_only_expected_database_state() -> None:
    validate_profile(TEST_SETTINGS, "postgresql")
    validate_identity("test_db", "test_role", "dev_db", "dev_role")
    validate_marker(
        ("test_db", "test_role", TEST_DATABASE_MARKER, True, True, True),
        "test_db",
        "test_role",
    )
    validate_lock((True,))
    validate_tables(set())
    validate_tables(EXPECTED_TABLES)
    validate_empty((False,))


def test_competition_tables_are_explicitly_allowed() -> None:
    tables = {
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
    }
    assert tables <= EXPECTED_TABLES
    validate_tables(tables)

# SPDX-License-Identifier: AGPL-3.0-only

from typing import Literal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from fantacalciodummysystem.competitions.exceptions import (
    CompetitionConflict,
    InvalidCompetition,
)
from fantacalciodummysystem.competitions.models import Competition
from fantacalciodummysystem.competitions.validators import (
    MAX_SEASON_START_YEAR,
    MAX_SOURCE_VERSION,
    MIN_SEASON_START_YEAR,
    CompetitionMetadata,
    CompetitionStatus,
    next_source_version,
    normalize_metadata,
    normalize_text,
    validate_season_start_year,
    validate_source_version,
    validate_transition,
)


@pytest.mark.parametrize("year", [1988, 1989, 2026, 2027])
def test_supported_season(year: int) -> None:
    assert validate_season_start_year(year, current_year=2026) == year
    assert Competition(season_start_year=year).season_label == f"{year}/{year + 1}"


@pytest.mark.parametrize("year", [1987, 2028, 9999, True, "2026", 2026.0, None])
def test_unsupported_season(year: object) -> None:
    with pytest.raises(InvalidCompetition, match="season_start_year"):
        validate_season_start_year(year, current_year=2026)


def test_four_digit_season_limit() -> None:
    assert validate_season_start_year(9998, current_year=9999) == 9998
    with pytest.raises(InvalidCompetition):
        validate_season_start_year(9999, current_year=9999)


@pytest.mark.parametrize("name", ["", " \t\n", "\x00", "\ud800", "x" * 151])
def test_invalid_names(name: str) -> None:
    with pytest.raises(InvalidCompetition):
        normalize_metadata(CompetitionMetadata(name=name, season_start_year=1988))


@pytest.mark.parametrize("description", ["x" * 2001, "\x00", "\udfff"])
def test_invalid_descriptions(description: str) -> None:
    with pytest.raises(InvalidCompetition):
        normalize_metadata(CompetitionMetadata("League", 1988, description))


def test_normalization_preserves_unicode_and_internal_whitespace() -> None:
    metadata = CompetitionMetadata("  Città  A ", 1988, "  note\n2 ")
    assert normalize_metadata(metadata) == CompetitionMetadata(
        "Città  A", 1988, "note\n2"
    )
    assert normalize_metadata(CompetitionMetadata("x" * 150, 1988, "x" * 2000)) == (
        CompetitionMetadata("x" * 150, 1988, "x" * 2000)
    )
    with pytest.raises(InvalidCompetition, match="string"):
        normalize_text(None, field="name", maximum=150)


@pytest.mark.parametrize("value", [0, -1, MAX_SOURCE_VERSION + 1, True, 1.0, "1", None])
def test_invalid_source_versions(value: object) -> None:
    with pytest.raises(InvalidCompetition, match="expected_source_version"):
        validate_source_version(value)


def test_source_version_exhaustion() -> None:
    assert validate_source_version(MAX_SOURCE_VERSION) == MAX_SOURCE_VERSION
    with pytest.raises(CompetitionConflict, match="exhausted"):
        next_source_version(MAX_SOURCE_VERSION)


@pytest.mark.parametrize("current", list(CompetitionStatus))
@pytest.mark.parametrize("target", list(CompetitionStatus))
def test_complete_transition_policy(
    current: CompetitionStatus, target: CompetitionStatus
) -> None:
    allowed = {
        (CompetitionStatus.DRAFT, CompetitionStatus.ACTIVE),
        (CompetitionStatus.DRAFT, CompetitionStatus.ARCHIVED),
        (CompetitionStatus.ACTIVE, CompetitionStatus.COMPLETED),
        (CompetitionStatus.ACTIVE, CompetitionStatus.ARCHIVED),
        (CompetitionStatus.COMPLETED, CompetitionStatus.ACTIVE),
        (CompetitionStatus.COMPLETED, CompetitionStatus.ARCHIVED),
    }
    if (current, target) in allowed:
        validate_transition(current, target)
    else:
        with pytest.raises(CompetitionConflict):
            validate_transition(current, target)


def test_invalid_lifecycle_state() -> None:
    with pytest.raises(CompetitionConflict):
        validate_transition("invalid", CompetitionStatus.ARCHIVED)


@given(st.integers(min_value=1, max_value=MAX_SOURCE_VERSION - 1))
def test_source_version_monotonicity(version: int) -> None:
    assert validate_source_version(version) == version
    assert next_source_version(version) == version + 1


@given(st.integers(min_value=MIN_SEASON_START_YEAR, max_value=MAX_SEASON_START_YEAR))
def test_season_labels_are_consecutive(year: int) -> None:
    assert validate_season_start_year(year, current_year=9998) == year
    first, last = Competition(season_start_year=year).season_label.split("/")
    assert int(last) - int(first) == 1


EXCLUDED_CATEGORIES: tuple[Literal["Cs"]] = ("Cs",)


@given(
    st.text(
        alphabet=st.characters(
            exclude_categories=EXCLUDED_CATEGORIES,
            exclude_characters="\x00",
        ),
        max_size=150,
    )
)
def test_optional_text_normalization_is_idempotent(value: str) -> None:
    normalized = normalize_text(value, field="description", maximum=150)
    assert normalized == value.strip()
    assert normalize_text(normalized, field="description", maximum=150) == normalized

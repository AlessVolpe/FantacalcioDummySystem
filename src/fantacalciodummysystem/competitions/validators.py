# SPDX-License-Identifier: AGPL-3.0-only

"""Competition input and lifecycle policy; no database access."""

from dataclasses import dataclass

from django.db.models import TextChoices
from django.utils import timezone

from .exceptions import CompetitionConflict, InvalidCompetition

MIN_SEASON_START_YEAR = 1988
MAX_SEASON_START_YEAR = 9998
MAX_NAME_LENGTH = 150
MAX_DESCRIPTION_LENGTH = 2000
MAX_REASON_LENGTH = 500
MAX_SOURCE_VERSION = 2**63 - 1


class CompetitionStatus(TextChoices):
    DRAFT = "draft", "Draft"
    ACTIVE = "active", "Active"
    COMPLETED = "completed", "Completed"
    ARCHIVED = "archived", "Archived"


ALLOWED_TRANSITIONS: dict[CompetitionStatus, frozenset[CompetitionStatus]] = {
    CompetitionStatus.DRAFT: frozenset(
        (CompetitionStatus.ACTIVE, CompetitionStatus.ARCHIVED)
    ),
    CompetitionStatus.ACTIVE: frozenset(
        (CompetitionStatus.COMPLETED, CompetitionStatus.ARCHIVED)
    ),
    CompetitionStatus.COMPLETED: frozenset(
        (CompetitionStatus.ACTIVE, CompetitionStatus.ARCHIVED)
    ),
    CompetitionStatus.ARCHIVED: frozenset(),
}


@dataclass(frozen=True, slots=True)
class CompetitionMetadata:
    name: str
    season_start_year: int
    description: str = ""


def normalize_text(
    value: object, *, field: str, maximum: int, required: bool = False
) -> str:
    if not isinstance(value, str):
        raise InvalidCompetition(f"{field} must be a string")
    # Validate the original value before trimming; never silently discard NULs.
    if "\x00" in value:
        raise InvalidCompetition(f"{field} contains invalid characters")
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeEncodeError as exc:
        raise InvalidCompetition(f"{field} contains invalid Unicode") from exc
    normalized = value.strip()
    if len(normalized) > maximum or (required and not normalized):
        raise InvalidCompetition(f"{field} has an invalid length")
    return normalized


def validate_season_start_year(
    value: object, *, current_year: int | None = None
) -> int:
    # UTC, independent of local machine time zones; injectable for tests.
    year = timezone.now().year if current_year is None else current_year
    maximum = min(year + 1, MAX_SEASON_START_YEAR)
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not MIN_SEASON_START_YEAR <= value <= maximum
    ):
        raise InvalidCompetition("season_start_year is outside the supported range")
    return value


def normalize_metadata(metadata: CompetitionMetadata) -> CompetitionMetadata:
    return CompetitionMetadata(
        name=normalize_text(
            metadata.name, field="name", maximum=MAX_NAME_LENGTH, required=True
        ),
        description=normalize_text(
            metadata.description, field="description", maximum=MAX_DESCRIPTION_LENGTH
        ),
        season_start_year=validate_season_start_year(metadata.season_start_year),
    )


def validate_source_version(value: object) -> int:
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 1 <= value <= MAX_SOURCE_VERSION
    ):
        raise InvalidCompetition("expected_source_version must be a positive integer")
    return value


def next_source_version(value: int) -> int:
    if value >= MAX_SOURCE_VERSION:
        raise CompetitionConflict("Competition source version exhausted")
    return value + 1


def validate_transition(current: str, target: CompetitionStatus) -> None:
    try:
        status = CompetitionStatus(current)
    except ValueError as exc:
        raise CompetitionConflict("Invalid competition lifecycle state") from exc
    if target not in ALLOWED_TRANSITIONS[status]:
        raise CompetitionConflict("Competition lifecycle transition is not allowed")

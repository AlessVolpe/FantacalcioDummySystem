# SPDX-License-Identifier: AGPL-3.0-only

"""Common immutable import candidate; source identities are not database IDs."""

import hashlib
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from time import monotonic

from ..exceptions import InvalidCompetition

MAX_XLSX_BYTES = 1024 * 1024
MAX_JSON_BYTES = 512 * 1024
MAX_REQUEST_BYTES = 2 * 1024 * 1024
MAX_EXPANDED_BYTES = 8 * 1024 * 1024
MAX_MEMBER_BYTES = 4 * 1024 * 1024
MAX_MEMBERS = 64
MAX_RATIO = 200
MAX_ROWS = 256
MAX_COLUMNS = 11
MAX_CELLS = 4096
MAX_MERGES = 128
MAX_STRINGS = 4096
MAX_TEAMS = 20
MAX_ROUNDS = 38
MAX_SCORES = MAX_TEAMS * MAX_ROUNDS
MAX_U32 = 2**32 - 1
MAX_TEXT_BYTES = 2048
PARSE_SECONDS = 5.0
FORMAT_VERSION = 1


class ImportFormat(StrEnum):
    JSON = "fds-json-v1"
    XLSX = "fantacalcio-calendar-xlsx-v1"


class ImportStatus(StrEnum):
    FINAL = "FINAL"
    PENDING = "PENDING"


class ImportParseError(InvalidCompetition):
    """An invalid or unsupported source document (safe, fixed diagnostic)."""


@dataclass(frozen=True, slots=True)
class SourceTeam:
    source_id: str
    name: str


@dataclass(frozen=True, slots=True, order=True)
class SourceFixture:
    home_id: str
    away_id: str


@dataclass(frozen=True, slots=True)
class SourceRound:
    league_ordinal: int
    serie_a_matchday: int
    fixtures: tuple[SourceFixture, ...]


@dataclass(frozen=True, slots=True)
class SourceScore:
    team_id: str
    serie_a_matchday: int
    points_tenths: int
    status: ImportStatus


@dataclass(frozen=True, slots=True)
class ReportedResult:
    serie_a_matchday: int
    home_id: str
    away_id: str
    home_goals: int
    away_goals: int


@dataclass(frozen=True, slots=True)
class SourceRules:
    preset: str | None
    goal_thresholds_tenths: tuple[int, ...]
    post_eighth_step_tenths: int
    limit_victory_enabled: bool
    limit_victory_max_gap_tenths: int
    limit_victory_include_subthreshold: bool
    limit_draw_enabled: bool
    limit_draw_min_gap_tenths: int
    limit_draw_include_subthreshold: bool
    home_advantage_enabled: bool
    home_advantage_tenths: int
    home_advantage_exclude_final_cycle: bool


@dataclass(frozen=True, slots=True)
class SourcePolicy:
    win_points: int
    draw_points: int
    loss_points: int
    ranking_criteria: tuple[str, ...]
    native_reference: bool = False


@dataclass(frozen=True, slots=True)
class ImportCandidate:
    format: ImportFormat
    source_sha256: str
    season_start_year: int
    teams: tuple[SourceTeam, ...]
    rounds: tuple[SourceRound, ...]
    scores: tuple[SourceScore, ...]
    reported_results: tuple[ReportedResult, ...] = ()
    rules: SourceRules | None = None
    sporting_policy: SourcePolicy | None = None


@dataclass(frozen=True, slots=True)
class ParseDeadline:
    expires: float

    @classmethod
    def start(cls) -> "ParseDeadline":
        return cls(monotonic() + PARSE_SECONDS)

    def check(self) -> None:
        if monotonic() > self.expires:
            raise ImportParseError("Import parsing deadline exceeded")


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def checked_text(value: object, *, limit: int, trim: bool = False) -> str:
    if not isinstance(value, str) or "\x00" in value:
        raise ImportParseError("Invalid source text")
    try:
        length = len(value.encode("utf-8"))
    except UnicodeError as exc:
        raise ImportParseError("Invalid source text") from exc
    if not 1 <= length <= limit or not value.strip():
        raise ImportParseError("Source text exceeds its bound or is empty")
    return value.strip() if trim else value


def integer(value: object, *, minimum: int = 0, maximum: int = MAX_U32) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ImportParseError("Expected an exact integer")
    if not minimum <= value <= maximum:
        raise ImportParseError("Integer outside import bounds")
    return value


def flag(value: object) -> bool:
    if not isinstance(value, bool):
        raise ImportParseError("Expected a boolean")
    return value


def exact_tenths(raw: str) -> int:
    """Interpret bounded XML decimal lexical values without binary rounding."""
    if (
        len(raw) > 128
        or re.fullmatch(
            r"[+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,4})?", raw
        )
        is None
    ):
        raise ImportParseError("Invalid numeric score cell")
    try:
        value = Decimal(raw)
    except InvalidOperation as exc:
        raise ImportParseError("Invalid numeric score cell") from exc
    if not value.is_finite() or value < 0:
        raise ImportParseError("Invalid numeric score cell")
    if value.is_zero():
        return 0
    _, digits, exponent = value.as_tuple()
    if not isinstance(exponent, int):
        raise ImportParseError("Invalid score exponent")
    end = len(digits)
    while digits[end - 1] == 0:
        end -= 1
        exponent += 1
    power = exponent + 1
    if power < 0 or end + power > 10:
        raise ImportParseError("Score is not representable in integer tenths")
    result = 0
    for digit in digits[:end]:
        result = result * 10 + digit
    return integer(result * 10**power)


def validate_candidate(value: ImportCandidate) -> ImportCandidate:
    """Validate complete source structure before resolving persistent identities.

    The application layer must additionally run the existing UUID-based domain
    validators under the aggregate lock, including rule and score capacity.
    """
    year = integer(value.season_start_year, minimum=1988, maximum=9998)
    maximum = 34 if year < 2004 else 38
    roster = {team.source_id for team in value.teams}
    if (
        not 2 <= len(roster) <= MAX_TEAMS
        or len(roster) % 2
        or len(roster) != len(value.teams)
    ):
        raise ImportParseError("Invalid source roster")
    for team in value.teams:
        checked_text(team.source_id, limit=255)
        checked_text(team.name, limit=255)
    rounds = tuple(sorted(value.rounds, key=lambda row: row.league_ordinal))
    if not 1 <= len(rounds) <= maximum:
        raise ImportParseError("Invalid number of source rounds")
    fixtures: set[tuple[int, str, str]] = set()
    previous = 0
    for ordinal, row in enumerate(rounds, 1):
        if (
            row.league_ordinal != ordinal
            or not previous < row.serie_a_matchday <= maximum
        ):
            raise ImportParseError("Invalid source round mapping")
        previous = row.serie_a_matchday
        participants = [
            team for pair in row.fixtures for team in (pair.home_id, pair.away_id)
        ]
        if len(participants) != len(roster) or set(participants) != roster:
            raise ImportParseError("Invalid round participation")
        fixtures.update(
            (row.serie_a_matchday, f.home_id, f.away_id) for f in row.fixtures
        )
    expected = {(row.serie_a_matchday, team) for row in rounds for team in roster}
    scores = {(s.serie_a_matchday, s.team_id): s for s in value.scores}
    if len(scores) != len(value.scores) or set(scores) != expected:
        raise ImportParseError("Invalid source score matrix")
    totals: dict[str, int] = {}
    for score in value.scores:
        integer(score.points_tenths)
        if score.status == ImportStatus.PENDING and score.points_tenths != 0:
            raise ImportParseError("Pending score must be zero")
        if score.status == ImportStatus.FINAL:
            totals[score.team_id] = integer(
                totals.get(score.team_id, 0) + score.points_tenths
            )
    seen: set[tuple[int, str, str]] = set()
    for result in value.reported_results:
        key = (result.serie_a_matchday, result.home_id, result.away_id)
        if key in seen or key not in fixtures:
            raise ImportParseError("Invalid reported result identity")
        seen.add(key)
        integer(result.home_goals)
        integer(result.away_goals)
        if any(
            scores[(result.serie_a_matchday, team)].status != ImportStatus.FINAL
            for team in (result.home_id, result.away_id)
        ):
            raise ImportParseError("Reported result requires finalized observations")
    return ImportCandidate(
        value.format,
        value.source_sha256,
        year,
        tuple(sorted(value.teams, key=lambda team: team.source_id)),
        tuple(
            SourceRound(
                row.league_ordinal, row.serie_a_matchday, tuple(sorted(row.fixtures))
            )
            for row in rounds
        ),
        tuple(
            sorted(
                value.scores, key=lambda score: (score.serie_a_matchday, score.team_id)
            )
        ),
        tuple(
            sorted(
                value.reported_results,
                key=lambda row: (row.serie_a_matchday, row.home_id, row.away_id),
            )
        ),
        value.rules,
        value.sporting_policy,
    )

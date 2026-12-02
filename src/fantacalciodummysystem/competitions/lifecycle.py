# SPDX-License-Identifier: AGPL-3.0-only

"""Source validation and lifecycle transitions; never invoke CRD here."""

from dataclasses import dataclass
from uuid import UUID

from django.db import transaction
from django.db.models import TextChoices

from .calendar import _as_inputs, _load_calendar
from .calendar_validation import normalize_team_name, validate_calendar
from .exceptions import CompetitionConflict, InvalidCompetition
from .models import Competition, CompetitionLifecycleEvent, Team
from .rules import _load_rules
from .scores import _score_inputs
from .scoring_validation import (
    CRD_DEFAULT_PRESET,
    CRD_DEFAULT_RULES,
    RULE_FORMAT_VERSION,
    ScoreStatus,
    finalized_prefix,
    normalize_scores,
    validate_rules,
    validate_score_capacity,
)
from .services import _advance_source, _lock_owned_competition, _locked_competition
from .validators import (
    MAX_REASON_LENGTH,
    CompetitionStatus,
    normalize_text,
    validate_transition,
)


class ValidationIssue(TextChoices):
    CALENDAR = "invalid_calendar", "Invalid calendar or roster"
    MATRIX = "invalid_score_matrix", "Invalid score matrix"
    RULES = "invalid_rules", "Missing or invalid rules"
    BASIS = "unconfirmed_score_basis", "Unconfirmed raw score basis"
    CAPACITY = "score_capacity", "Native score capacity exceeded"


@dataclass(frozen=True, slots=True)
class ValidationReport:
    source_version: int
    issues: tuple[ValidationIssue, ...]
    team_count: int
    round_count: int
    expected_scores: int
    score_count: int
    final_count: int
    pending_count: int
    finalized_prefix_rounds: int

    @property
    def valid(self) -> bool:
        return not self.issues

    @property
    def all_final(self) -> bool:
        return (
            self.valid
            and self.expected_scores > 0
            and self.final_count == self.expected_scores
        )


def _validate_locked(competition: Competition) -> ValidationReport:
    teams = list(Team.objects.filter(competition=competition))
    team_ids = [team.id for team in teams]
    calendar = _load_calendar(competition)
    rounds = _as_inputs(calendar)
    days = [item.serie_a_matchday for item in rounds]
    issues: list[ValidationIssue] = []
    try:
        for team in teams:
            if normalize_team_name(team.name) != team.name:
                raise InvalidCompetition("Noncanonical team name")
        validate_calendar(
            team_ids=team_ids,
            rounds=rounds,
            season_start_year=competition.season_start_year,
        )
    except InvalidCompetition:
        issues.append(ValidationIssue.CALENDAR)
    scores = _score_inputs(competition)
    expected = {(team, day) for team in team_ids for day in days}
    try:
        normalize_scores(scores)
        if {(item.team_id, item.serie_a_matchday) for item in scores} != expected:
            raise InvalidCompetition("Incomplete score matrix")
    except InvalidCompetition:
        issues.append(ValidationIssue.MATRIX)
    rules = _load_rules(competition)
    try:
        if rules is None or rules.format_version != RULE_FORMAT_VERSION:
            raise InvalidCompetition("Rules must be explicitly configured")
        validate_rules(rules.configuration)
        if (
            rules.preset == CRD_DEFAULT_PRESET
            and rules.configuration != CRD_DEFAULT_RULES
        ):
            raise InvalidCompetition("Preset values do not match its version")
    except InvalidCompetition:
        issues.append(ValidationIssue.RULES)
    if not competition.score_basis_confirmed:
        issues.append(ValidationIssue.BASIS)
    try:
        validate_score_capacity(scores, rules.configuration if rules else None)
    except InvalidCompetition:
        issues.append(ValidationIssue.CAPACITY)
    return ValidationReport(
        competition.source_version,
        tuple(issues),
        len(teams),
        len(rounds),
        len(expected),
        len(scores),
        sum(item.status == ScoreStatus.FINAL for item in scores),
        sum(item.status == ScoreStatus.PENDING for item in scores),
        finalized_prefix(days, team_ids, scores),
    )


@transaction.atomic
def validate_competition(*, actor_id: UUID, competition_id: UUID) -> ValidationReport:
    return _validate_locked(
        _lock_owned_competition(actor_id=actor_id, competition_id=competition_id)
    )


def _transition(
    *,
    actor_id: UUID,
    competition_id: UUID,
    expected_source_version: int,
    target: CompetitionStatus,
    reason: str,
) -> Competition:
    competition = _locked_competition(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
    )
    validate_transition(competition.status, target)
    previous = competition.status
    clean = normalize_text(
        reason,
        field="reason",
        maximum=MAX_REASON_LENGTH,
        required=previous == CompetitionStatus.COMPLETED,
    )
    report = _validate_locked(competition)
    if not report.valid or (
        target == CompetitionStatus.COMPLETED and not report.all_final
    ):
        raise CompetitionConflict(
            "Competition does not satisfy transition prerequisites"
        )
    _advance_source(competition)
    competition.status = target
    competition.save(update_fields=["status"])
    CompetitionLifecycleEvent.objects.create(
        competition=competition,
        actor_id=actor_id,
        from_status=previous,
        to_status=target,
        source_version=competition.source_version,
        occurred_at=competition.updated_at,
        reason=clean,
    )
    return competition


@transaction.atomic
def activate_competition(
    *,
    actor_id: UUID,
    competition_id: UUID,
    expected_source_version: int,
    reason: str = "",
) -> Competition:
    return _transition(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
        target=CompetitionStatus.ACTIVE,
        reason=reason,
    )


@transaction.atomic
def complete_competition(
    *,
    actor_id: UUID,
    competition_id: UUID,
    expected_source_version: int,
    reason: str = "",
) -> Competition:
    return _transition(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
        target=CompetitionStatus.COMPLETED,
        reason=reason,
    )


@transaction.atomic
def reopen_competition(
    *, actor_id: UUID, competition_id: UUID, expected_source_version: int, reason: str
) -> Competition:
    return _transition(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
        target=CompetitionStatus.ACTIVE,
        reason=reason,
    )

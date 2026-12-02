# SPDX-License-Identifier: AGPL-3.0-only

"""Locked historical score operations; no opponent-dependent computation."""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from django.db import transaction

from .exceptions import CompetitionConflict, InvalidCompetition
from .models import Competition, Round, Score, ScoreCorrection, Team
from .scoring_validation import (
    ScoreInput,
    ScoreStatus,
    normalize_scores,
    validate_score_capacity,
)
from .services import (
    _advance_source,
    _lock_owned_competition,
    _locked_competition,
    _require_editable,
)
from .validators import MAX_REASON_LENGTH, CompetitionStatus, normalize_text


@dataclass(frozen=True, slots=True)
class ScoreSnapshot:
    source_version: int
    scores: tuple[ScoreInput, ...]


def _score_inputs(competition: Competition) -> tuple[ScoreInput, ...]:
    return tuple(
        ScoreInput(
            row.team_id,
            row.round.serie_a_matchday,
            row.points_tenths,
            ScoreStatus(row.status),
        )
        for row in Score.objects.filter(competition=competition)
        .select_related("round")
        .order_by("round__serie_a_matchday", "team_id")
    )


def _initialize_pending(competition: Competition) -> None:
    teams = list(
        Team.objects.filter(competition=competition).values_list("id", flat=True)
    )
    rounds = list(
        Round.objects.filter(competition=competition).values_list("id", flat=True)
    )
    existing = set(
        Score.objects.filter(competition=competition).values_list("round_id", "team_id")
    )
    Score.objects.bulk_create(
        [
            Score(competition=competition, round_id=round_id, team_id=team_id)
            for round_id in rounds
            for team_id in teams
            if (round_id, team_id) not in existing
        ]
    )


@transaction.atomic
def get_scores(*, actor_id: UUID, competition_id: UUID) -> ScoreSnapshot:
    competition = _lock_owned_competition(
        actor_id=actor_id, competition_id=competition_id
    )
    return ScoreSnapshot(competition.source_version, _score_inputs(competition))


def _write_scores(
    *,
    actor_id: UUID,
    competition_id: UUID,
    expected_source_version: int,
    scores: Sequence[ScoreInput],
    correction_reason: str | None,
) -> ScoreSnapshot:
    # Local import keeps rule reads independent of this module's initialization.
    from .rules import _load_rules

    competition = _locked_competition(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
    )
    _require_editable(competition)
    if correction_reason is not None:
        correction_reason = normalize_text(
            correction_reason,
            field="correction reason",
            maximum=MAX_REASON_LENGTH,
            required=True,
        )
    candidate = normalize_scores(scores)
    rows = {
        (row.team_id, row.round.serie_a_matchday): row
        for row in Score.objects.filter(competition=competition).select_related("round")
    }
    desired = {
        (item.team_id, item.serie_a_matchday): item
        for item in _score_inputs(competition)
    }
    changes: list[tuple[Score, ScoreInput]] = []
    for item in candidate:
        key = (item.team_id, item.serie_a_matchday)
        if key not in rows:
            raise InvalidCompetition(
                "Score references an unknown competition observation"
            )
        if desired[key] == item:
            continue
        row = rows[key]
        if row.status == ScoreStatus.FINAL and correction_reason is None:
            raise CompetitionConflict(
                "Changing a final score requires an explicit correction"
            )
        changes.append((row, item))
        desired[key] = item
    rules = _load_rules(competition)
    validate_score_capacity(desired.values(), rules.configuration if rules else None)
    if not changes:
        return ScoreSnapshot(competition.source_version, _score_inputs(competition))
    _advance_source(competition)
    now = competition.updated_at
    audits: list[ScoreCorrection] = []
    changed_rows: list[Score] = []
    for row, item in changes:
        if row.status == ScoreStatus.FINAL:
            assert correction_reason is not None
            audits.append(
                ScoreCorrection(
                    competition=competition,
                    actor_id=actor_id,
                    team_id=item.team_id,
                    serie_a_matchday=item.serie_a_matchday,
                    old_points_tenths=row.points_tenths,
                    new_points_tenths=item.points_tenths,
                    new_status=item.status,
                    reason=correction_reason,
                    source_version=competition.source_version,
                    occurred_at=now,
                )
            )
        row.points_tenths = item.points_tenths
        row.status = item.status
        row.updated_at = now
        changed_rows.append(row)
    Score.objects.bulk_update(changed_rows, ["points_tenths", "status", "updated_at"])
    ScoreCorrection.objects.bulk_create(audits)
    return ScoreSnapshot(competition.source_version, _score_inputs(competition))


@transaction.atomic
def update_scores(
    *,
    actor_id: UUID,
    competition_id: UUID,
    expected_source_version: int,
    scores: Sequence[ScoreInput],
) -> ScoreSnapshot:
    return _write_scores(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
        scores=scores,
        correction_reason=None,
    )


@transaction.atomic
def correct_scores(
    *,
    actor_id: UUID,
    competition_id: UUID,
    expected_source_version: int,
    scores: Sequence[ScoreInput],
    reason: str,
) -> ScoreSnapshot:
    return _write_scores(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
        scores=scores,
        correction_reason=reason,
    )


@transaction.atomic
def confirm_score_basis(
    *,
    actor_id: UUID,
    competition_id: UUID,
    expected_source_version: int,
    confirmed: object = True,
) -> Competition:
    competition = _locked_competition(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
    )
    _require_editable(competition)
    if not isinstance(confirmed, bool):
        raise InvalidCompetition("Score-basis confirmation must be boolean")
    if not confirmed and competition.status != CompetitionStatus.DRAFT:
        raise CompetitionConflict("Active competition requires confirmed raw scores")
    if competition.score_basis_confirmed != confirmed:
        competition.score_basis_confirmed = confirmed
        competition.save(update_fields=["score_basis_confirmed"])
        _advance_source(competition)
    return competition

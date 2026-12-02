# SPDX-License-Identifier: AGPL-3.0-only

"""Preview and atomic application using existing competition domain invariants."""

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from uuid import UUID

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from ..calendar import _reconcile_fixtures, _reconcile_rounds
from ..exceptions import CompetitionConflict, CompetitionNotFound, InvalidCompetition
from ..lifecycle import _validate_locked
from ..models import (
    Competition,
    CompetitionImport,
    CompetitionRules,
    CompetitionSportingPolicy,
    Score,
    ScoreCorrection,
    Team,
)
from ..scores import _initialize_pending
from ..services import _advance_source, _locked_competition, get_competition
from ..validators import MAX_REASON_LENGTH, CompetitionStatus, normalize_text
from .candidate import ImportCandidate, ImportStatus
from .mapping import suggestions
from .preview import binding, issue_token, verify_token
from .provenance import evidence, latest_import
from .reconciliation import PreparedImport, describe, existing_teams, prepare_locked


@dataclass(frozen=True, slots=True)
class AppliedImport:
    source_version: int
    record: CompetitionImport
    created: bool


@transaction.atomic
def preview_import(
    *,
    actor_id: UUID,
    competition_id: UUID,
    expected_source_version: int,
    candidate: ImportCandidate,
    mapping: Mapping[str, UUID | None] | None,
) -> dict[str, object]:
    competition = _locked_competition(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
    )
    if competition.status not in (CompetitionStatus.DRAFT, CompetitionStatus.ACTIVE):
        raise CompetitionConflict("Competition is not editable")
    result: dict[str, object] = {
        "source_version": str(competition.source_version),
        "source_format": candidate.format.value,
        "source_sha256": candidate.source_sha256,
        "season_start_year": candidate.season_start_year,
        "team_count": len(candidate.teams),
        "round_count": len(candidate.rounds),
        "final_count": sum(
            row.status == ImportStatus.FINAL for row in candidate.scores
        ),
        "pending_count": sum(
            row.status == ImportStatus.PENDING for row in candidate.scores
        ),
        "reported_result_count": len(candidate.reported_results),
        "suggestions": suggestions(candidate, existing_teams(competition)),
        "plan": None,
        "preview_token": None,
    }
    if mapping is not None:
        plan = prepare_locked(competition, candidate, mapping)
        result["plan"] = describe(plan)
        result["preview_token"] = issue_token(
            binding(
                actor_id=actor_id,
                competition_id=competition_id,
                source_version=competition.source_version,
                candidate=candidate,
                mapping=mapping,
                plan=describe(plan),
            )
        )
    return result


def _store_rules_and_policy(competition: Competition, plan: PreparedImport) -> None:
    if plan.rules_changed:
        if plan.rules is None:
            raise InvalidCompetition("Import cannot erase configured match rules")
        defaults: dict[str, object] = dict(asdict(plan.rules))
        defaults["goal_thresholds_tenths"] = list(plan.rules.goal_thresholds_tenths)
        defaults["preset"] = plan.preset
        defaults["updated_at"] = competition.updated_at
        CompetitionRules.objects.update_or_create(
            competition=competition, defaults=defaults
        )
    if plan.policy_changed:
        if plan.policy is None:
            raise InvalidCompetition("Import cannot erase configured sporting policy")
        policy = plan.policy
        CompetitionSportingPolicy.objects.update_or_create(
            competition=competition,
            defaults={
                "format_version": policy.format_version,
                "origin": policy.origin.value,
                "win_points": policy.configuration.win_points,
                "draw_points": policy.configuration.draw_points,
                "loss_points": policy.configuration.loss_points,
                "ranking_criteria": [
                    item.value for item in policy.configuration.ranking_criteria
                ],
                "updated_at": competition.updated_at,
            },
        )


def _apply_plan(
    competition: Competition,
    plan: PreparedImport,
    candidate: ImportCandidate,
    actor_id: UUID,
    reason: str,
) -> None:
    # All checks are completed by prepare_locked before any mutation. This is
    # the single source-version advance for the entire import, including audit.
    _advance_source(competition)
    now = competition.updated_at
    competition.season_start_year = candidate.season_start_year
    competition.score_basis_confirmed = True
    competition.save(update_fields=["season_start_year", "score_basis_confirmed"])
    Team.objects.bulk_create(
        [
            Team(
                id=team.team_id,
                competition=competition,
                name=team.source_name,
                created_at=now,
                updated_at=now,
            )
            for team in plan.teams
            if team.create
        ]
    )
    if plan.calendar_changed:
        records = _reconcile_rounds(competition, plan.rounds)
        for round_input in plan.rounds:
            _reconcile_fixtures(
                competition, records[round_input.league_ordinal], round_input.fixtures
            )
        _initialize_pending(competition)
    rows = {
        (row.round.serie_a_matchday, row.team_id): row
        for row in Score.objects.filter(competition=competition).select_related("round")
    }
    changed: list[Score] = []
    for observation in plan.scores:
        row = rows[(observation.serie_a_matchday, observation.team_id)]
        if (
            row.points_tenths != observation.points_tenths
            or row.status != observation.status
        ):
            row.points_tenths = observation.points_tenths
            row.status = observation.status.value
            row.updated_at = now
            changed.append(row)
    Score.objects.bulk_update(changed, ["points_tenths", "status", "updated_at"])
    ScoreCorrection.objects.bulk_create(
        [
            ScoreCorrection(
                competition=competition,
                actor_id=actor_id,
                team_id=change.old.team_id,
                serie_a_matchday=change.old.serie_a_matchday,
                old_points_tenths=change.old.points_tenths,
                new_points_tenths=change.new.points_tenths,
                new_status=change.new.status.value,
                reason=reason,
                source_version=competition.source_version,
                occurred_at=now,
            )
            for change in plan.corrections
        ]
    )
    _store_rules_and_policy(competition, plan)
    if (
        competition.status == CompetitionStatus.ACTIVE
        and not _validate_locked(competition).valid
    ):
        raise CompetitionConflict(
            "Imported source would invalidate an active competition"
        )


@transaction.atomic
def apply_import(
    *,
    actor_id: UUID,
    competition_id: UUID,
    expected_source_version: int,
    candidate: ImportCandidate,
    mapping: Mapping[str, UUID | None],
    preview_token: str,
    confirm_score_basis: bool,
    confirm_result_status: bool,
    confirm_corrections: bool = False,
    correction_reason: str = "",
    confirm_season_change: bool = False,
) -> AppliedImport:
    competition = _locked_competition(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
    )
    if confirm_score_basis is not True or confirm_result_status is not True:
        raise InvalidCompetition(
            "Explicit score-basis and result-status confirmation required"
        )
    plan = prepare_locked(competition, candidate, mapping)
    verify_token(
        preview_token,
        binding(
            actor_id=actor_id,
            competition_id=competition_id,
            source_version=competition.source_version,
            candidate=candidate,
            mapping=mapping,
            plan=describe(plan),
        ),
    )
    if plan.season_changed and confirm_season_change is not True:
        raise CompetitionConflict("Confirm the previewed season change")
    if plan.corrections and confirm_corrections is not True:
        raise CompetitionConflict("Confirm the previewed finalized-score corrections")
    reason = normalize_text(
        correction_reason,
        field="correction reason",
        maximum=MAX_REASON_LENGTH,
        required=bool(plan.corrections),
    )
    source = evidence(candidate, plan)
    previous = latest_import(competition)
    if not plan.source_changed and previous is not None and previous.evidence == source:
        return AppliedImport(competition.source_version, previous, False)
    _apply_plan(competition, plan, candidate, actor_id, reason)
    record = CompetitionImport.objects.create(
        competition=competition,
        created_by_id=actor_id,
        source_version=competition.source_version,
        source_format=candidate.format.value,
        source_sha256=candidate.source_sha256,
        evidence=source,
        created_at=timezone.now(),
    )
    return AppliedImport(competition.source_version, record, True)


def list_imports(
    *, actor_id: UUID, competition_id: UUID
) -> QuerySet[CompetitionImport]:
    get_competition(actor_id=actor_id, competition_id=competition_id)
    return (
        CompetitionImport.objects.filter(
            competition_id=competition_id,
            competition__owner_id=actor_id,
            competition__owner__is_active=True,
            competition__owner__email_verified_at__isnull=False,
        )
        .defer("evidence")
        .order_by("-source_version")
    )


def get_import(
    *, actor_id: UUID, competition_id: UUID, import_id: UUID
) -> CompetitionImport:
    get_competition(actor_id=actor_id, competition_id=competition_id)
    try:
        return CompetitionImport.objects.get(
            pk=import_id,
            competition_id=competition_id,
            competition__owner_id=actor_id,
            competition__owner__is_active=True,
            competition__owner__email_verified_at__isnull=False,
        )
    except CompetitionImport.DoesNotExist as exc:
        raise CompetitionNotFound("Competition import not found") from exc

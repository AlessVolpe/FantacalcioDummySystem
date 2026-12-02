# SPDX-License-Identifier: AGPL-3.0-only

"""Build a validated import plan under the existing competition aggregate lock."""

from collections.abc import Mapping
from dataclasses import dataclass
from uuid import UUID

from ..calendar import _as_inputs, _load_calendar
from ..calendar_validation import FixtureInput, RoundInput, validate_calendar
from ..exceptions import CompetitionConflict
from ..models import Competition, Team
from ..rules import _load_rules
from ..scores import _score_inputs
from ..scoring_validation import (
    CRD_DEFAULT_PRESET,
    CRD_DEFAULT_RULES,
    RuleConfiguration,
    ScoreInput,
    ScoreStatus,
    normalize_scores,
    validate_rules,
    validate_score_capacity,
)
from ..services import _require_editable
from ..snapshot_validation import (
    POLICY_FORMAT_VERSION,
    PolicyOrigin,
    RankingCriterion,
    SportingPolicy,
    SportingPolicyInput,
    classify_policy,
    validate_stored_policy,
)
from ..sporting_policy import _load_policy
from ..validators import CompetitionStatus, validate_season_start_year
from .candidate import ImportCandidate, SourcePolicy, SourceRules
from .mapping import ExistingTeam, ResolvedTeam, resolve_mapping


@dataclass(frozen=True, slots=True)
class ScoreChange:
    old: ScoreInput
    new: ScoreInput


@dataclass(frozen=True, slots=True)
class PreparedImport:
    teams: tuple[ResolvedTeam, ...]
    rounds: tuple[RoundInput, ...]
    scores: tuple[ScoreInput, ...]
    rules: RuleConfiguration | None
    preset: str
    policy: SportingPolicy | None
    season_changed: bool
    calendar_changed: bool
    scores_changed: bool
    rules_changed: bool
    policy_changed: bool
    basis_changed: bool
    corrections: tuple[ScoreChange, ...]
    added_rounds: int
    removed_rounds: int
    remapped_rounds: int
    added_fixtures: int
    removed_fixtures: int
    newly_final: int

    @property
    def source_changed(self) -> bool:
        return any(
            (
                self.season_changed,
                self.calendar_changed,
                self.scores_changed,
                self.rules_changed,
                self.policy_changed,
                self.basis_changed,
                any(team.create for team in self.teams),
            )
        )


def _rules(value: SourceRules) -> tuple[RuleConfiguration, str]:
    clean = validate_rules(
        RuleConfiguration(
            value.goal_thresholds_tenths,
            value.post_eighth_step_tenths,
            value.limit_victory_enabled,
            value.limit_victory_max_gap_tenths,
            value.limit_victory_include_subthreshold,
            value.limit_draw_enabled,
            value.limit_draw_min_gap_tenths,
            value.limit_draw_include_subthreshold,
            value.home_advantage_enabled,
            value.home_advantage_tenths,
            value.home_advantage_exclude_final_cycle,
        )
    )
    if value.preset is not None and (
        value.preset != CRD_DEFAULT_PRESET or clean != CRD_DEFAULT_RULES
    ):
        raise CompetitionConflict("Import preset does not match the supported version")
    return clean, value.preset or ""


def _policy(value: SourcePolicy) -> SportingPolicy:
    return validate_stored_policy(
        SportingPolicy(
            POLICY_FORMAT_VERSION,
            PolicyOrigin.NATIVE_REFERENCE
            if value.native_reference
            else PolicyOrigin.DECLARED,
            SportingPolicyInput(
                value.win_points,
                value.draw_points,
                value.loss_points,
                tuple(RankingCriterion(item) for item in value.ranking_criteria),
            ),
        )
    )


def existing_teams(competition: Competition) -> tuple[ExistingTeam, ...]:
    return tuple(
        ExistingTeam(team.id, team.name)
        for team in Team.objects.filter(competition=competition).order_by("id")
    )


def prepare_locked(
    competition: Competition,
    candidate: ImportCandidate,
    mapping: Mapping[str, UUID | None],
) -> PreparedImport:
    _require_editable(competition)
    previous_rounds = _as_inputs(_load_calendar(competition))
    previous_scores = _score_inputs(competition)
    season_changed = competition.season_start_year != candidate.season_start_year
    can_change_roster = (
        competition.status == CompetitionStatus.DRAFT and not previous_rounds
    )
    if season_changed and not can_change_roster:
        raise CompetitionConflict("Cannot change the season of this import target")
    year = validate_season_start_year(candidate.season_start_year)
    teams = resolve_mapping(
        candidate, mapping, existing_teams(competition), allow_create=can_change_roster
    )
    identities = {team.source_id: team.team_id for team in teams}
    rounds = validate_calendar(
        team_ids=list(identities.values()),
        season_start_year=year,
        rounds=tuple(
            RoundInput(
                row.league_ordinal,
                row.serie_a_matchday,
                tuple(
                    FixtureInput(identities[f.home_id], identities[f.away_id])
                    for f in row.fixtures
                ),
            )
            for row in candidate.rounds
        ),
    )
    scores = normalize_scores(
        tuple(
            ScoreInput(
                identities[row.team_id],
                row.serie_a_matchday,
                row.points_tenths,
                ScoreStatus(row.status.value),
            )
            for row in candidate.scores
        )
    )
    old_days = {row.league_ordinal: row.serie_a_matchday for row in previous_rounds}
    new_days = {row.league_ordinal: row.serie_a_matchday for row in rounds}
    final_days = {
        row.serie_a_matchday
        for row in previous_scores
        if row.status == ScoreStatus.FINAL
    }
    if any(
        day in final_days and new_days.get(ordinal) != day
        for ordinal, day in old_days.items()
    ):
        raise CompetitionConflict("Cannot remove or remap a finalized observation")
    before = {(row.serie_a_matchday, row.team_id): row for row in previous_scores}
    after = {(row.serie_a_matchday, row.team_id): row for row in scores}
    corrections: list[ScoreChange] = []
    for key, old in before.items():
        if old.status == ScoreStatus.FINAL:
            new = after.get(key)
            if new is None:
                raise CompetitionConflict("Cannot remove a finalized observation")
            if new != old:
                corrections.append(ScoreChange(old, new))
    old_rules = _load_rules(competition)
    configuration = old_rules.configuration if old_rules is not None else None
    preset = old_rules.preset if old_rules is not None else ""
    if candidate.rules is not None:
        configuration, preset = _rules(candidate.rules)
    validate_score_capacity(scores, configuration)
    if competition.status == CompetitionStatus.ACTIVE and configuration is None:
        raise CompetitionConflict("Active competition requires explicit scoring rules")
    old_policy = _load_policy(competition)
    policy = (
        _policy(candidate.sporting_policy)
        if candidate.sporting_policy is not None
        else old_policy
    )
    before_pairs = {
        (row.league_ordinal, row.serie_a_matchday, pair)
        for row in previous_rounds
        for pair in row.fixtures
    }
    after_pairs = {
        (row.league_ordinal, row.serie_a_matchday, pair)
        for row in rounds
        for pair in row.fixtures
    }
    newly_final = sum(
        row.status == ScoreStatus.FINAL
        and (key not in before or before[key].status == ScoreStatus.PENDING)
        for key, row in after.items()
    )
    return PreparedImport(
        teams,
        rounds,
        scores,
        configuration,
        preset,
        policy,
        season_changed,
        previous_rounds != rounds,
        before != after,
        (old_rules.configuration if old_rules else None) != configuration
        or (old_rules.preset if old_rules else "") != preset,
        old_policy != policy,
        not competition.score_basis_confirmed,
        tuple(corrections),
        len(new_days.keys() - old_days.keys()),
        len(old_days.keys() - new_days.keys()),
        sum(
            old_days[key] != new_days[key] for key in old_days.keys() & new_days.keys()
        ),
        len(after_pairs - before_pairs),
        len(before_pairs - after_pairs),
        newly_final,
    )


def describe(plan: PreparedImport) -> dict[str, object]:
    return {
        "new_teams": sum(team.create for team in plan.teams),
        "added_rounds": plan.added_rounds,
        "removed_rounds": plan.removed_rounds,
        "remapped_rounds": plan.remapped_rounds,
        "added_fixtures": plan.added_fixtures,
        "removed_fixtures": plan.removed_fixtures,
        "newly_final": plan.newly_final,
        "season_changed": plan.season_changed,
        "rules_changed": plan.rules_changed,
        "policy_changed": plan.policy_changed,
        "score_basis_changed": plan.basis_changed,
        "native_compatibility": classify_policy(plan.policy).value,
        "corrections": [
            {
                "team_id": str(change.old.team_id),
                "serie_a_matchday": change.old.serie_a_matchday,
                "old_points_tenths": change.old.points_tenths,
                "old_status": change.old.status.value,
                "new_points_tenths": change.new.points_tenths,
                "new_status": change.new.status.value,
            }
            for change in plan.corrections
        ],
    }

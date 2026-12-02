# SPDX-License-Identifier: AGPL-3.0-only

"""Explicit versioned scoring configuration, not match resolution."""

from dataclasses import dataclass
from uuid import UUID

from django.db import transaction

from .exceptions import InvalidCompetition
from .models import Competition, CompetitionRules
from .scores import _score_inputs
from .scoring_validation import (
    CRD_DEFAULT_PRESET,
    CRD_DEFAULT_RULES,
    RuleConfiguration,
    validate_rules,
    validate_score_capacity,
)
from .services import (
    _advance_source,
    _lock_owned_competition,
    _locked_competition,
    _require_editable,
)


@dataclass(frozen=True, slots=True)
class RulesSnapshot:
    source_version: int
    format_version: int
    preset: str
    configuration: RuleConfiguration


def _load_rules(competition: Competition) -> RulesSnapshot | None:
    row = CompetitionRules.objects.filter(competition=competition).first()
    if row is None:
        return None
    return RulesSnapshot(
        competition.source_version,
        row.format_version,
        row.preset,
        RuleConfiguration(
            tuple(row.goal_thresholds_tenths),
            row.post_eighth_step_tenths,
            row.limit_victory_enabled,
            row.limit_victory_max_gap_tenths,
            row.limit_victory_include_subthreshold,
            row.limit_draw_enabled,
            row.limit_draw_min_gap_tenths,
            row.limit_draw_include_subthreshold,
            row.home_advantage_enabled,
            row.home_advantage_tenths,
            row.home_advantage_exclude_final_cycle,
        ),
    )


@transaction.atomic
def get_rules(*, actor_id: UUID, competition_id: UUID) -> RulesSnapshot | None:
    return _load_rules(
        _lock_owned_competition(actor_id=actor_id, competition_id=competition_id)
    )


def _store_rules(
    *,
    actor_id: UUID,
    competition_id: UUID,
    expected_source_version: int,
    configuration: RuleConfiguration,
    preset: str,
) -> RulesSnapshot:
    competition = _locked_competition(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
    )
    _require_editable(competition)
    clean = validate_rules(configuration)
    validate_score_capacity(_score_inputs(competition), clean)
    old = _load_rules(competition)
    if old is not None and old.configuration == clean and old.preset == preset:
        return old
    _advance_source(competition)
    row, _ = CompetitionRules.objects.update_or_create(
        competition=competition,
        defaults={
            "preset": preset,
            "goal_thresholds_tenths": list(clean.goal_thresholds_tenths),
            "post_eighth_step_tenths": clean.post_eighth_step_tenths,
            "limit_victory_enabled": clean.limit_victory_enabled,
            "limit_victory_max_gap_tenths": clean.limit_victory_max_gap_tenths,
            "limit_victory_include_subthreshold": clean.limit_victory_include_subthreshold,
            "limit_draw_enabled": clean.limit_draw_enabled,
            "limit_draw_min_gap_tenths": clean.limit_draw_min_gap_tenths,
            "limit_draw_include_subthreshold": clean.limit_draw_include_subthreshold,
            "home_advantage_enabled": clean.home_advantage_enabled,
            "home_advantage_tenths": clean.home_advantage_tenths,
            "home_advantage_exclude_final_cycle": clean.home_advantage_exclude_final_cycle,
            "updated_at": competition.updated_at,
        },
    )
    return RulesSnapshot(competition.source_version, row.format_version, preset, clean)


@transaction.atomic
def set_rules(
    *,
    actor_id: UUID,
    competition_id: UUID,
    expected_source_version: int,
    configuration: RuleConfiguration,
) -> RulesSnapshot:
    return _store_rules(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
        configuration=configuration,
        preset="",
    )


@transaction.atomic
def select_rule_preset(
    *, actor_id: UUID, competition_id: UUID, expected_source_version: int, preset: str
) -> RulesSnapshot:
    if preset != CRD_DEFAULT_PRESET:
        raise InvalidCompetition("Unknown scoring preset")
    return _store_rules(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
        configuration=CRD_DEFAULT_RULES,
        preset=preset,
    )

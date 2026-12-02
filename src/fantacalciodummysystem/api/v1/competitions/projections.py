# SPDX-License-Identifier: AGPL-3.0-only

"""Explicit public response projections; no implicit ORM field exposure."""

from typing import Any

from rest_framework import serializers

from fantacalciodummysystem.competitions.calendar import (
    CalendarSnapshot,
    StoredFixture,
    StoredRound,
)
from fantacalciodummysystem.competitions.lifecycle import ValidationReport
from fantacalciodummysystem.competitions.models import (
    Competition,
    CompetitionLifecycleEvent,
    CompetitionRevision,
    ScoreCorrection,
    Team,
)
from fantacalciodummysystem.competitions.rules import RulesSnapshot
from fantacalciodummysystem.competitions.scores import ScoreSnapshot
from fantacalciodummysystem.competitions.scoring_validation import (
    RuleConfiguration,
    ScoreInput,
)
from fantacalciodummysystem.competitions.snapshot_validation import (
    SportingPolicy,
    SportingPolicyInput,
)


class CompetitionSerializer(serializers.Serializer[Competition]):
    id = serializers.UUIDField()
    name = serializers.CharField()
    description = serializers.CharField()
    season_start_year = serializers.IntegerField()
    season_label = serializers.CharField()
    status = serializers.CharField()
    source_version = serializers.CharField()
    score_basis_confirmed = serializers.BooleanField()
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()
    archived_at = serializers.DateTimeField(allow_null=True)


class TeamSerializer(serializers.Serializer[Team]):
    id = serializers.UUIDField()
    name = serializers.CharField()
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()


class FixtureSerializer(serializers.Serializer[StoredFixture]):
    id = serializers.CharField()
    home_team_id = serializers.UUIDField()
    away_team_id = serializers.UUIDField()


class RoundSerializer(serializers.Serializer[StoredRound]):
    id = serializers.CharField()
    league_ordinal = serializers.IntegerField()
    serie_a_matchday = serializers.IntegerField()
    fixtures = FixtureSerializer(many=True)


class CalendarSerializer(serializers.Serializer[CalendarSnapshot]):
    source_version = serializers.CharField()
    rounds = RoundSerializer(many=True)


class ScoreSerializer(serializers.Serializer[ScoreInput]):
    team_id = serializers.UUIDField()
    serie_a_matchday = serializers.IntegerField()
    points_tenths = serializers.IntegerField()
    status = serializers.CharField()


class ScoresSerializer(serializers.Serializer[ScoreSnapshot]):
    source_version = serializers.CharField()
    scores = ScoreSerializer(many=True)


class RuleValuesSerializer(serializers.Serializer[RuleConfiguration]):
    goal_thresholds_tenths = serializers.ListField(child=serializers.IntegerField())
    post_eighth_step_tenths = serializers.IntegerField()
    limit_victory_enabled = serializers.BooleanField()
    limit_victory_max_gap_tenths = serializers.IntegerField()
    limit_victory_include_subthreshold = serializers.BooleanField()
    limit_draw_enabled = serializers.BooleanField()
    limit_draw_min_gap_tenths = serializers.IntegerField()
    limit_draw_include_subthreshold = serializers.BooleanField()
    home_advantage_enabled = serializers.BooleanField()
    home_advantage_tenths = serializers.IntegerField()
    home_advantage_exclude_final_cycle = serializers.BooleanField()


class RulesSerializer(serializers.Serializer[RulesSnapshot]):
    format_version = serializers.IntegerField()
    preset = serializers.CharField()
    configuration = RuleValuesSerializer()


class RulesEnvelopeSerializer(serializers.Serializer[dict[str, Any]]):
    source_version = serializers.CharField()
    rules = RulesSerializer(allow_null=True)


class PolicyValuesSerializer(serializers.Serializer[SportingPolicyInput]):
    win_points = serializers.IntegerField()
    draw_points = serializers.IntegerField()
    loss_points = serializers.IntegerField()
    ranking_criteria = serializers.ListField(child=serializers.CharField())


class PolicySerializer(serializers.Serializer[SportingPolicy]):
    format_version = serializers.IntegerField()
    origin = serializers.CharField()
    configuration = PolicyValuesSerializer()


class PolicyEnvelopeSerializer(serializers.Serializer[dict[str, Any]]):
    source_version = serializers.CharField()
    policy = PolicySerializer(allow_null=True)
    native_compatibility = serializers.CharField()


class ValidationSerializer(serializers.Serializer[ValidationReport]):
    source_version = serializers.CharField()
    issues = serializers.ListField(child=serializers.CharField())
    team_count = serializers.IntegerField()
    round_count = serializers.IntegerField()
    expected_scores = serializers.IntegerField()
    score_count = serializers.IntegerField()
    final_count = serializers.IntegerField()
    pending_count = serializers.IntegerField()
    finalized_prefix_rounds = serializers.IntegerField()
    valid = serializers.BooleanField()
    all_final = serializers.BooleanField()


class RevisionSerializer(serializers.Serializer[CompetitionRevision]):
    id = serializers.UUIDField()
    revision_number = serializers.CharField()
    source_version = serializers.CharField()
    format_version = serializers.IntegerField()
    content_sha256 = serializers.CharField()
    created_by_id = serializers.UUIDField()
    created_at = serializers.DateTimeField()
    reason = serializers.CharField()


class RevisionDetailSerializer(RevisionSerializer):
    snapshot = serializers.JSONField()


class LifecycleEventSerializer(serializers.Serializer[CompetitionLifecycleEvent]):
    id = serializers.CharField()
    actor_id = serializers.UUIDField()
    from_status = serializers.CharField(allow_null=True)
    to_status = serializers.CharField()
    source_version = serializers.CharField()
    occurred_at = serializers.DateTimeField()
    reason = serializers.CharField()


class ScoreCorrectionSerializer(serializers.Serializer[ScoreCorrection]):
    id = serializers.CharField()
    actor_id = serializers.UUIDField()
    team_id = serializers.UUIDField()
    serie_a_matchday = serializers.IntegerField()
    old_points_tenths = serializers.IntegerField()
    new_points_tenths = serializers.IntegerField()
    new_status = serializers.CharField()
    reason = serializers.CharField()
    source_version = serializers.CharField()
    occurred_at = serializers.DateTimeField()

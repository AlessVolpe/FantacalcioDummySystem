# SPDX-License-Identifier: AGPL-3.0-only

"""Strict transport validation; sporting and aggregate invariants stay in the domain."""

from typing import Any, override
from uuid import UUID

from rest_framework import serializers

from fantacalciodummysystem.competitions.calendar_validation import (
    MAX_MATCHDAYS,
    MAX_TEAM_NAME_BYTES,
    MAX_TEAMS,
    FixtureInput,
    RoundInput,
)
from fantacalciodummysystem.competitions.scoring_validation import (
    CRD_DEFAULT_PRESET,
    MAX_SCORE_CELLS,
    MAX_U32,
    RuleConfiguration,
    ScoreInput,
    ScoreStatus,
)
from fantacalciodummysystem.competitions.snapshot_validation import (
    RankingCriterion,
    SportingPolicyInput,
)
from fantacalciodummysystem.competitions.validators import (
    MAX_DESCRIPTION_LENGTH,
    MAX_NAME_LENGTH,
    MAX_REASON_LENGTH,
    MAX_SEASON_START_YEAR,
    MIN_SEASON_START_YEAR,
)


class StrictIntegerField(serializers.IntegerField):
    @override
    def to_internal_value(self, data: Any) -> int:
        if type(data) is not int:
            raise serializers.ValidationError("Expected a JSON integer.")
        return super().to_internal_value(data)


class StrictBooleanField(serializers.BooleanField):
    @override
    def to_internal_value(self, data: Any) -> bool:
        if type(data) is not bool:
            raise serializers.ValidationError("Expected a JSON boolean.")
        return super().to_internal_value(data)


class StrictStringField(serializers.CharField):
    @override
    def to_internal_value(self, data: Any) -> str:
        if not isinstance(data, str) or "\x00" in data:
            raise serializers.ValidationError("Expected valid JSON text.")
        try:
            data.encode("utf-8", errors="strict")
        except UnicodeError as exc:
            raise serializers.ValidationError("Expected valid Unicode text.") from exc
        return super().to_internal_value(data)


class StrictUUIDField(serializers.UUIDField):
    @override
    def to_internal_value(self, data: Any) -> UUID:
        if not isinstance(data, str) or len(data) != 36:
            raise serializers.ValidationError("Expected a canonical UUID string.")
        value = super().to_internal_value(data)
        if str(value) != data:
            raise serializers.ValidationError("Expected a canonical UUID string.")
        return value


class StrictChoiceField(serializers.ChoiceField):
    @override
    def to_internal_value(self, data: Any) -> str:
        if not isinstance(data, str):
            raise serializers.ValidationError("Expected a JSON string choice.")
        return super().to_internal_value(data)


class StrictListField(serializers.ListField):
    @override
    def to_internal_value(self, data: Any) -> list[Any]:
        if not isinstance(data, list):
            raise serializers.ValidationError("Expected a JSON array.")
        if self.max_length is not None and len(data) > self.max_length:
            raise serializers.ValidationError("Too many array elements.")
        return super().to_internal_value(data)


class StrictObjectSerializer(serializers.Serializer[dict[str, Any]]):
    @override
    def to_internal_value(self, data: Any) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise serializers.ValidationError(
                {"non_field_errors": ["Expected a JSON object."]}
            )
        permitted = {name for name, field in self.fields.items() if not field.read_only}
        if not set(data) <= permitted:
            raise serializers.ValidationError(
                {"non_field_errors": ["Unexpected request member."]}
            )
        return dict(super().to_internal_value(data))


def uint_field(*, minimum: int = 0, maximum: int = MAX_U32) -> StrictIntegerField:
    return StrictIntegerField(min_value=minimum, max_value=maximum)


class MetadataCreateSerializer(StrictObjectSerializer):
    name = StrictStringField(max_length=MAX_NAME_LENGTH)
    season_start_year = uint_field(
        minimum=MIN_SEASON_START_YEAR, maximum=MAX_SEASON_START_YEAR
    )
    description = StrictStringField(
        max_length=MAX_DESCRIPTION_LENGTH, allow_blank=True, required=False, default=""
    )


class MetadataPatchSerializer(StrictObjectSerializer):
    name = StrictStringField(max_length=MAX_NAME_LENGTH, required=False)
    season_start_year = StrictIntegerField(
        min_value=MIN_SEASON_START_YEAR,
        max_value=MAX_SEASON_START_YEAR,
        required=False,
    )
    description = StrictStringField(
        max_length=MAX_DESCRIPTION_LENGTH, allow_blank=True, required=False
    )

    @override
    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if not attrs:
            raise serializers.ValidationError(
                "At least one metadata field is required."
            )
        return attrs


class TeamInputSerializer(StrictObjectSerializer):
    name = StrictStringField(max_length=MAX_TEAM_NAME_BYTES)


class FixtureInputSerializer(StrictObjectSerializer):
    home_team_id = StrictUUIDField()
    away_team_id = StrictUUIDField()


class RoundInputSerializer(StrictObjectSerializer):
    league_ordinal = uint_field(minimum=1, maximum=MAX_MATCHDAYS)
    serie_a_matchday = uint_field(minimum=1, maximum=MAX_MATCHDAYS)
    fixtures = StrictListField(
        child=FixtureInputSerializer(), allow_empty=False, max_length=MAX_TEAMS // 2
    )


class CalendarInputSerializer(StrictObjectSerializer):
    rounds = StrictListField(
        child=RoundInputSerializer(), allow_empty=False, max_length=MAX_MATCHDAYS
    )


class ScoreInputSerializer(StrictObjectSerializer):
    team_id = StrictUUIDField()
    serie_a_matchday = uint_field(minimum=1, maximum=MAX_MATCHDAYS)
    points_tenths = uint_field()
    status = StrictChoiceField(choices=ScoreStatus.values)


class ScoresInputSerializer(StrictObjectSerializer):
    scores = StrictListField(
        child=ScoreInputSerializer(), allow_empty=False, max_length=MAX_SCORE_CELLS
    )


class CorrectionsInputSerializer(ScoresInputSerializer):
    reason = StrictStringField(max_length=MAX_REASON_LENGTH)


class ReasonSerializer(StrictObjectSerializer):
    reason = StrictStringField(
        max_length=MAX_REASON_LENGTH, allow_blank=True, default=""
    )


class RequiredReasonSerializer(StrictObjectSerializer):
    reason = StrictStringField(max_length=MAX_REASON_LENGTH)


class ScoreBasisSerializer(StrictObjectSerializer):
    confirmed = StrictBooleanField()


class RuleConfigurationSerializer(StrictObjectSerializer):
    goal_thresholds_tenths = StrictListField(
        child=uint_field(), min_length=8, max_length=8
    )
    post_eighth_step_tenths = uint_field(minimum=1)
    limit_victory_enabled = StrictBooleanField()
    limit_victory_max_gap_tenths = uint_field()
    limit_victory_include_subthreshold = StrictBooleanField()
    limit_draw_enabled = StrictBooleanField()
    limit_draw_min_gap_tenths = uint_field()
    limit_draw_include_subthreshold = StrictBooleanField()
    home_advantage_enabled = StrictBooleanField()
    home_advantage_tenths = uint_field()
    home_advantage_exclude_final_cycle = StrictBooleanField()


class RulesInputSerializer(StrictObjectSerializer):
    mode = StrictChoiceField(choices=("custom", "preset"))
    configuration = RuleConfigurationSerializer(required=False)
    preset = StrictChoiceField(choices=(CRD_DEFAULT_PRESET,), required=False)

    @override
    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        field = "configuration" if attrs["mode"] == "custom" else "preset"
        if set(attrs) != {"mode", field}:
            raise serializers.ValidationError("Supply exactly the selected rule mode.")
        return attrs


class PolicyConfigurationSerializer(StrictObjectSerializer):
    win_points = uint_field()
    draw_points = uint_field()
    loss_points = uint_field()
    ranking_criteria = StrictListField(
        child=StrictChoiceField(choices=[item.value for item in RankingCriterion]),
        min_length=1,
        max_length=len(RankingCriterion),
    )


class PolicyInputSerializer(StrictObjectSerializer):
    mode = StrictChoiceField(choices=("custom", "native_reference"))
    configuration = PolicyConfigurationSerializer(required=False)

    @override
    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        fields = {"mode", "configuration"} if attrs["mode"] == "custom" else {"mode"}
        if set(attrs) != fields:
            raise serializers.ValidationError(
                "Supply exactly the selected policy mode."
            )
        return attrs


def round_inputs(data: dict[str, Any]) -> tuple[RoundInput, ...]:
    return tuple(
        RoundInput(
            row["league_ordinal"],
            row["serie_a_matchday"],
            tuple(
                FixtureInput(item["home_team_id"], item["away_team_id"])
                for item in row["fixtures"]
            ),
        )
        for row in data["rounds"]
    )


def score_inputs(data: dict[str, Any]) -> tuple[ScoreInput, ...]:
    return tuple(
        ScoreInput(
            row["team_id"],
            row["serie_a_matchday"],
            row["points_tenths"],
            ScoreStatus(row["status"]),
        )
        for row in data["scores"]
    )


def rule_input(data: dict[str, Any]) -> RuleConfiguration:
    return RuleConfiguration(
        tuple(data["goal_thresholds_tenths"]),
        data["post_eighth_step_tenths"],
        data["limit_victory_enabled"],
        data["limit_victory_max_gap_tenths"],
        data["limit_victory_include_subthreshold"],
        data["limit_draw_enabled"],
        data["limit_draw_min_gap_tenths"],
        data["limit_draw_include_subthreshold"],
        data["home_advantage_enabled"],
        data["home_advantage_tenths"],
        data["home_advantage_exclude_final_cycle"],
    )


def policy_input(data: dict[str, Any]) -> SportingPolicyInput:
    return SportingPolicyInput(
        data["win_points"],
        data["draw_points"],
        data["loss_points"],
        tuple(RankingCriterion(value) for value in data["ranking_criteria"]),
    )

# SPDX-License-Identifier: AGPL-3.0-only

"""FDS snapshot v1 canonical bytes and validated source projection."""

import hashlib
import json
from collections.abc import Sequence
from uuid import UUID

from .calendar_validation import RoundInput, normalize_team_name, validate_calendar
from .exceptions import InvalidCompetition
from .scoring_validation import (
    CRD_DEFAULT_PRESET,
    CRD_DEFAULT_RULES,
    RULE_FORMAT_VERSION,
    RuleConfiguration,
    ScoreInput,
    normalize_scores,
    validate_rules,
    validate_score_capacity,
)
from .snapshot_validation import (
    NATIVE_REFERENCE_RELEASE,
    NATIVE_REFERENCE_WIRE,
    PROVENANCE_FORMAT_VERSION,
    SNAPSHOT_FORMAT_VERSION,
    SportingPolicy,
    classify_policy,
    validate_stored_policy,
)
from .validators import (
    MAX_DESCRIPTION_LENGTH,
    MAX_NAME_LENGTH,
    CompetitionMetadata,
    normalize_text,
)

MAX_SNAPSHOT_BYTES = 512 * 1024
MAX_JSON_DEPTH = 16
MAX_JSON_INTEGER = 2**63 - 1


def _check_text(value: str) -> None:
    if "\x00" in value:
        raise InvalidCompetition("Snapshot text contains NUL")
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeEncodeError as exc:
        raise InvalidCompetition("Snapshot text contains invalid Unicode") from exc


def _check_json(value: object, depth: int = 0) -> None:
    if depth > MAX_JSON_DEPTH:
        raise InvalidCompetition("Snapshot nesting limit exceeded")
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, int):
        if not -MAX_JSON_INTEGER - 1 <= value <= MAX_JSON_INTEGER:
            raise InvalidCompetition("Snapshot integer outside signed bigint range")
    elif isinstance(value, str):
        _check_text(value)
    elif isinstance(value, list):
        for item in value:
            _check_json(item, depth + 1)
    elif isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise InvalidCompetition("Snapshot keys must be strings")
            _check_text(key)
            _check_json(item, depth + 1)
    else:
        raise InvalidCompetition("Unsupported snapshot JSON value")


def canonical_bytes(snapshot: object) -> bytes:
    """FDS v1, not RFC 8785: object keys sort by Unicode code point."""
    if not isinstance(snapshot, dict):
        raise InvalidCompetition("Snapshot must be a JSON object")
    _check_json(snapshot)
    result = json.dumps(
        snapshot,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    if len(result) > MAX_SNAPSHOT_BYTES:
        raise InvalidCompetition("Snapshot byte limit exceeded")
    return result


def snapshot_digest(snapshot: object) -> str:
    return hashlib.sha256(canonical_bytes(snapshot)).hexdigest()


def _rules_object(configuration: RuleConfiguration) -> dict[str, object]:
    return {
        "goal_thresholds_tenths": list(configuration.goal_thresholds_tenths),
        "post_eighth_step_tenths": configuration.post_eighth_step_tenths,
        "limit_victory_enabled": configuration.limit_victory_enabled,
        "limit_victory_max_gap_tenths": configuration.limit_victory_max_gap_tenths,
        "limit_victory_include_subthreshold": configuration.limit_victory_include_subthreshold,
        "limit_draw_enabled": configuration.limit_draw_enabled,
        "limit_draw_min_gap_tenths": configuration.limit_draw_min_gap_tenths,
        "limit_draw_include_subthreshold": configuration.limit_draw_include_subthreshold,
        "home_advantage_enabled": configuration.home_advantage_enabled,
        "home_advantage_tenths": configuration.home_advantage_tenths,
        "home_advantage_exclude_final_cycle": configuration.home_advantage_exclude_final_cycle,
    }


def _policy_object(policy: SportingPolicy | None) -> dict[str, object] | None:
    if policy is None:
        return None
    clean = validate_stored_policy(policy)
    return {
        "format_version": clean.format_version,
        "origin": clean.origin.value,
        "championship_points": {
            "win": clean.configuration.win_points,
            "draw": clean.configuration.draw_points,
            "loss": clean.configuration.loss_points,
        },
        "ranking_criteria": [
            item.value for item in clean.configuration.ranking_criteria
        ],
    }


def build_snapshot(
    *,
    competition_id: UUID,
    metadata: CompetitionMetadata,
    teams: Sequence[tuple[UUID, str]],
    rounds: Sequence[RoundInput],
    scores: Sequence[ScoreInput],
    rules: RuleConfiguration,
    rules_format_version: int,
    preset: str,
    score_basis_confirmed: bool,
    policy: SportingPolicy | None,
    import_evidence: Sequence[dict[str, object]] = (),
) -> dict[str, object]:
    """Build from validated source values; no database identity or time dependency."""
    if len(import_evidence) > 1:
        raise InvalidCompetition("At most one effective import evidence record")
    if score_basis_confirmed is not True:
        raise InvalidCompetition("Score basis must be confirmed")
    if rules_format_version != RULE_FORMAT_VERSION or preset not in (
        "",
        CRD_DEFAULT_PRESET,
    ):
        raise InvalidCompetition("Unknown rule configuration version or preset")
    clean_rules = validate_rules(rules)
    if preset == CRD_DEFAULT_PRESET and clean_rules != CRD_DEFAULT_RULES:
        raise InvalidCompetition("Preset values do not match its version")
    team_ids = [team_id for team_id, _ in teams]
    canonical_rounds = validate_calendar(
        team_ids=team_ids, rounds=rounds, season_start_year=metadata.season_start_year
    )
    canonical_scores = normalize_scores(scores)
    expected = {
        (team, row.serie_a_matchday) for team in team_ids for row in canonical_rounds
    }
    if {(item.team_id, item.serie_a_matchday) for item in canonical_scores} != expected:
        raise InvalidCompetition("Incomplete score matrix")
    validate_score_capacity(canonical_scores, clean_rules)
    name = normalize_text(
        metadata.name, field="name", maximum=MAX_NAME_LENGTH, required=True
    )
    description = normalize_text(
        metadata.description, field="description", maximum=MAX_DESCRIPTION_LENGTH
    )
    if name != metadata.name or description != metadata.description:
        raise InvalidCompetition("Noncanonical competition metadata")
    team_rows: list[dict[str, object]] = []
    for team_id, team_name in sorted(teams, key=lambda item: item[0].bytes):
        if normalize_team_name(team_name) != team_name:
            raise InvalidCompetition("Noncanonical team name")
        team_rows.append({"uuid": str(team_id), "name": team_name})
    round_rows: list[dict[str, object]] = [
        {
            "league_ordinal": row.league_ordinal,
            "serie_a_matchday": row.serie_a_matchday,
            "fixtures": [
                {
                    "home_uuid": str(item.home_team_id),
                    "away_uuid": str(item.away_team_id),
                }
                for item in row.fixtures
            ],
        }
        for row in canonical_rounds
    ]
    score_rows: list[dict[str, object]] = [
        {
            "team_uuid": str(item.team_id),
            "serie_a_matchday": item.serie_a_matchday,
            "points_tenths": item.points_tenths,
            "status": item.status.value,
        }
        for item in canonical_scores
    ]
    imports = list(import_evidence)
    return {
        "format_version": SNAPSHOT_FORMAT_VERSION,
        "competition": {
            "uuid": str(competition_id),
            "name": name,
            "description": description,
            "season_start_year": metadata.season_start_year,
        },
        "teams": team_rows,
        "rounds": round_rows,
        "scores": score_rows,
        "rules": {
            "format_version": rules_format_version,
            "preset": preset,
            "configuration": _rules_object(clean_rules),
        },
        "score_basis": "team_intrinsic_confirmed",
        "sporting_policy": _policy_object(policy),
        "native_reference": {
            "engine": "CRD",
            "release": NATIVE_REFERENCE_RELEASE,
            "wire_version": NATIVE_REFERENCE_WIRE,
            "policy_compatibility": classify_policy(policy).value,
        },
        "provenance": {"format_version": PROVENANCE_FORMAT_VERSION, "imports": imports},
    }

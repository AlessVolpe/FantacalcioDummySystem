# SPDX-License-Identifier: AGPL-3.0-only

"""Versioned FDS source-document reader; distinct from revision and wire formats."""

import json
from typing import Any, Never

from .candidate import (
    FORMAT_VERSION,
    MAX_JSON_BYTES,
    MAX_ROUNDS,
    MAX_SCORES,
    MAX_TEAMS,
    ImportCandidate,
    ImportFormat,
    ImportParseError,
    ImportStatus,
    ParseDeadline,
    ReportedResult,
    SourceFixture,
    SourcePolicy,
    SourceRound,
    SourceRules,
    SourceScore,
    SourceTeam,
    checked_text,
    digest,
    flag,
    integer,
    validate_candidate,
)


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ImportParseError("Duplicate JSON member")
        result[key] = value
    return result


def _reject_number(value: str) -> Never:
    raise ImportParseError("Noninteger JSON number")


def _object(
    value: object, required: set[str], optional: set[str] | None = None
) -> dict[str, Any]:
    if (
        not isinstance(value, dict)
        or not required <= value.keys()
        or not value.keys() <= required | (optional or set())
    ):
        raise ImportParseError("Unexpected or missing JSON member")
    return value


def _array(value: object, maximum: int, minimum: int = 0) -> list[Any]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise ImportParseError("Invalid JSON array size")
    return value


def _source_id(value: object) -> str:
    return checked_text(value, limit=255)


def _rules(value: object) -> SourceRules:
    row = _object(value, {"mode"}, {"preset", "configuration"})
    if (
        row["mode"] == "preset"
        and set(row) == {"mode", "preset"}
        and row["preset"] == "crd-default-v3.1.4"
    ):
        return SourceRules(
            "crd-default-v3.1.4",
            (660, 700, 740, 780, 820, 860, 900, 940),
            40,
            False,
            0,
            False,
            False,
            0,
            False,
            False,
            0,
            False,
        )
    if row["mode"] != "custom" or set(row) != {"mode", "configuration"}:
        raise ImportParseError("Invalid rule selection")
    config = _object(
        row["configuration"],
        {
            "goal_thresholds_tenths",
            "post_eighth_step_tenths",
            "limit_victory_enabled",
            "limit_victory_max_gap_tenths",
            "limit_victory_include_subthreshold",
            "limit_draw_enabled",
            "limit_draw_min_gap_tenths",
            "limit_draw_include_subthreshold",
            "home_advantage_enabled",
            "home_advantage_tenths",
            "home_advantage_exclude_final_cycle",
        },
    )
    thresholds = tuple(
        integer(n) for n in _array(config["goal_thresholds_tenths"], 8, 8)
    )
    if thresholds[0] != 660 or any(
        a >= b for a, b in zip(thresholds, thresholds[1:], strict=False)
    ):
        raise ImportParseError("Invalid goal thresholds")
    enabled = flag(config["home_advantage_enabled"])
    return SourceRules(
        None,
        thresholds,
        integer(config["post_eighth_step_tenths"], minimum=1),
        flag(config["limit_victory_enabled"]),
        integer(config["limit_victory_max_gap_tenths"]),
        flag(config["limit_victory_include_subthreshold"]),
        flag(config["limit_draw_enabled"]),
        integer(config["limit_draw_min_gap_tenths"]),
        flag(config["limit_draw_include_subthreshold"]),
        enabled,
        integer(config["home_advantage_tenths"], minimum=int(enabled)),
        flag(config["home_advantage_exclude_final_cycle"]),
    )


def _policy(value: object) -> SourcePolicy:
    row = _object(value, {"mode"}, {"configuration"})
    if row["mode"] == "native_reference" and set(row) == {"mode"}:
        return SourcePolicy(
            3, 1, 0, ("championship_points", "fantasy_total", "goal_difference"), True
        )
    if row["mode"] != "custom" or set(row) != {"mode", "configuration"}:
        raise ImportParseError("Invalid sporting policy selection")
    config = _object(
        row["configuration"],
        {"win_points", "draw_points", "loss_points", "ranking_criteria"},
    )
    criteria = tuple(
        checked_text(n, limit=32) for n in _array(config["ranking_criteria"], 6, 1)
    )
    allowed = {
        "championship_points",
        "fantasy_total",
        "goal_difference",
        "goals_for",
        "goals_against",
        "head_to_head",
    }
    if (
        len(set(criteria)) != len(criteria)
        or not set(criteria) <= allowed
        or "championship_points" not in criteria
    ):
        raise ImportParseError("Invalid sporting policy criteria")
    return SourcePolicy(
        integer(config["win_points"]),
        integer(config["draw_points"]),
        integer(config["loss_points"]),
        criteria,
    )


def parse_fds_json(raw: bytes) -> ImportCandidate:
    deadline = ParseDeadline.start()
    if not 1 <= len(raw) <= MAX_JSON_BYTES:
        raise ImportParseError("JSON import byte limit exceeded")
    try:
        payload: object = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique,
            parse_float=_reject_number,
            parse_constant=_reject_number,
        )
    except (ValueError, RecursionError) as exc:
        raise ImportParseError("Invalid FDS JSON document") from exc
    root = _object(
        payload,
        {"format_version", "season_start_year", "teams", "rounds", "scores"},
        {"reported_results", "rules", "sporting_policy"},
    )
    if integer(root["format_version"], minimum=1, maximum=1) != FORMAT_VERSION:
        raise ImportParseError("Unknown FDS import version")
    year = integer(root["season_start_year"], minimum=1988, maximum=9998)
    teams: list[SourceTeam] = []
    for entry in _array(root["teams"], MAX_TEAMS, 2):
        row = _object(entry, {"source_id", "name"})
        teams.append(
            SourceTeam(
                _source_id(row["source_id"]),
                checked_text(row["name"], limit=255, trim=True),
            )
        )
    rounds: list[SourceRound] = []
    for entry in _array(root["rounds"], MAX_ROUNDS, 1):
        row = _object(entry, {"league_ordinal", "serie_a_matchday", "fixtures"})
        pairs: list[SourceFixture] = []
        for entry_pair in _array(row["fixtures"], MAX_TEAMS // 2, 1):
            pair = _object(entry_pair, {"home_id", "away_id"})
            pairs.append(
                SourceFixture(_source_id(pair["home_id"]), _source_id(pair["away_id"]))
            )
        rounds.append(
            SourceRound(
                integer(row["league_ordinal"], minimum=1, maximum=MAX_ROUNDS),
                integer(row["serie_a_matchday"], minimum=1, maximum=MAX_ROUNDS),
                tuple(pairs),
            )
        )
    scores: list[SourceScore] = []
    for entry in _array(root["scores"], MAX_SCORES, 1):
        deadline.check()
        row = _object(entry, {"team_id", "serie_a_matchday", "points_tenths", "status"})
        try:
            status = ImportStatus(row["status"])
        except (ValueError, TypeError) as exc:
            raise ImportParseError("Invalid score status") from exc
        scores.append(
            SourceScore(
                _source_id(row["team_id"]),
                integer(row["serie_a_matchday"], minimum=1, maximum=MAX_ROUNDS),
                integer(row["points_tenths"]),
                status,
            )
        )
    results: list[ReportedResult] = []
    for entry in _array(root.get("reported_results", []), MAX_SCORES // 2):
        row = _object(
            entry,
            {"serie_a_matchday", "home_id", "away_id", "home_goals", "away_goals"},
        )
        results.append(
            ReportedResult(
                integer(row["serie_a_matchday"], minimum=1, maximum=MAX_ROUNDS),
                _source_id(row["home_id"]),
                _source_id(row["away_id"]),
                integer(row["home_goals"]),
                integer(row["away_goals"]),
            )
        )
    rules = _rules(root["rules"]) if "rules" in root else None
    policy = _policy(root["sporting_policy"]) if "sporting_policy" in root else None
    candidate = validate_candidate(
        ImportCandidate(
            ImportFormat.JSON,
            digest(raw),
            year,
            tuple(teams),
            tuple(rounds),
            tuple(scores),
            tuple(results),
            rules,
            policy,
        )
    )
    deadline.check()
    return candidate

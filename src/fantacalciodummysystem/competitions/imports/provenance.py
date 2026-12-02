# SPDX-License-Identifier: AGPL-3.0-only

"""Bounded import evidence, separate from operational import history."""

from typing import Any

from ..calendar import _as_inputs, _load_calendar
from ..models import Competition, CompetitionImport
from ..scores import _score_inputs
from .candidate import ImportCandidate
from .reconciliation import PreparedImport


def evidence(candidate: ImportCandidate, plan: PreparedImport) -> dict[str, object]:
    identities = {team.source_id: str(team.team_id) for team in plan.teams}
    return {
        "format_version": 1,
        "source_format": candidate.format.value,
        "source_sha256": candidate.source_sha256,
        "season_start_year": candidate.season_start_year,
        "score_basis_confirmed": True,
        "result_status_confirmed": True,
        "team_mapping": [
            {"source_id": team.source_id, "team_uuid": str(team.team_id)}
            for team in plan.teams
        ],
        "rounds": [
            {
                "league_ordinal": row.league_ordinal,
                "serie_a_matchday": row.serie_a_matchday,
                "fixtures": [
                    {
                        "home_uuid": str(pair.home_team_id),
                        "away_uuid": str(pair.away_team_id),
                    }
                    for pair in row.fixtures
                ],
            }
            for row in plan.rounds
        ],
        "score_observations": [
            {
                "team_uuid": str(row.team_id),
                "serie_a_matchday": row.serie_a_matchday,
                "points_tenths": row.points_tenths,
                "status": row.status.value,
            }
            for row in plan.scores
        ],
        "reported_results": [
            {
                "serie_a_matchday": row.serie_a_matchday,
                "home_uuid": identities[row.home_id],
                "away_uuid": identities[row.away_id],
                "home_goals": row.home_goals,
                "away_goals": row.away_goals,
            }
            for row in sorted(
                candidate.reported_results,
                key=lambda row: (
                    row.serie_a_matchday,
                    identities[row.home_id],
                    identities[row.away_id],
                ),
            )
        ],
    }


def latest_import(competition: Competition) -> CompetitionImport | None:
    return (
        CompetitionImport.objects.filter(competition=competition)
        .order_by("-source_version")
        .first()
    )


def snapshot_evidence(competition: Competition) -> list[dict[str, object]]:
    """Project only matching observations from the latest effective import.

    Superseded evidence remains in history. Do not claim a provider reported the
    current result after a manual score or directed fixture correction.
    Caller holds the competition lock; historical revision documents are untouched.
    """
    record = latest_import(competition)
    if record is None or not competition.score_basis_confirmed:
        return []
    data: dict[str, Any] = record.evidence
    if data["season_start_year"] != competition.season_start_year:
        return []
    current_scores = {
        (str(row.team_id), row.serie_a_matchday): (row.points_tenths, row.status.value)
        for row in _score_inputs(competition)
    }
    current_rounds = {
        (row.league_ordinal, row.serie_a_matchday): {
            (str(pair.home_team_id), str(pair.away_team_id)) for pair in row.fixtures
        }
        for row in _as_inputs(_load_calendar(competition))
    }
    kept_scores = [
        row
        for row in data["score_observations"]
        if current_scores.get((row["team_uuid"], row["serie_a_matchday"]))
        == (row["points_tenths"], row["status"])
    ]
    score_keys = {(row["team_uuid"], row["serie_a_matchday"]) for row in kept_scores}
    kept_rounds: list[dict[str, Any]] = []
    matching_pairs: set[tuple[int, str, str]] = set()
    for row in data["rounds"]:
        key = (row["league_ordinal"], row["serie_a_matchday"])
        pairs = current_rounds.get(key, set())
        fixtures = [
            pair
            for pair in row["fixtures"]
            if (pair["home_uuid"], pair["away_uuid"]) in pairs
        ]
        if fixtures:
            kept_rounds.append({**row, "fixtures": fixtures})
            matching_pairs.update(
                (row["serie_a_matchday"], pair["home_uuid"], pair["away_uuid"])
                for pair in fixtures
            )
    kept_results = [
        row
        for row in data["reported_results"]
        if (row["serie_a_matchday"], row["home_uuid"], row["away_uuid"])
        in matching_pairs
        and (row["home_uuid"], row["serie_a_matchday"]) in score_keys
        and (row["away_uuid"], row["serie_a_matchday"]) in score_keys
    ]
    if not kept_scores and not kept_rounds:
        return []
    referenced = {row["team_uuid"] for row in kept_scores} | {
        team for _, home, away in matching_pairs for team in (home, away)
    }
    return [
        {
            **data,
            "score_observations": kept_scores,
            "rounds": kept_rounds,
            "reported_results": kept_results,
            "team_mapping": [
                row for row in data["team_mapping"] if row["team_uuid"] in referenced
            ],
        }
    ]

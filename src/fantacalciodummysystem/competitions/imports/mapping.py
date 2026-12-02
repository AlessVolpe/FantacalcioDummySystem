# SPDX-License-Identifier: AGPL-3.0-only

"""Explicit one-to-one source identity resolution."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID, uuid4

from .candidate import ImportCandidate, ImportParseError


@dataclass(frozen=True, slots=True)
class ExistingTeam:
    id: UUID
    name: str


@dataclass(frozen=True, slots=True)
class ResolvedTeam:
    source_id: str
    source_name: str
    team_id: UUID
    create: bool


def suggestions(
    candidate: ImportCandidate, existing: Sequence[ExistingTeam]
) -> list[dict[str, object]]:
    return [
        {
            "source_id": team.source_id,
            "name": team.name,
            "exact_matches": [str(row.id) for row in existing if row.name == team.name],
        }
        for team in candidate.teams
    ]


def resolve_mapping(
    candidate: ImportCandidate,
    mapping: Mapping[str, UUID | None],
    existing: Sequence[ExistingTeam],
    *,
    allow_create: bool,
) -> tuple[ResolvedTeam, ...]:
    if set(mapping) != {team.source_id for team in candidate.teams}:
        raise ImportParseError("Mapping must cover every source team exactly once")
    selected = [identity for identity in mapping.values() if identity is not None]
    if len(set(selected)) != len(selected) or set(selected) != {
        row.id for row in existing
    }:
        raise ImportParseError("Mapping must preserve the entire existing roster")
    if not allow_create and any(identity is None for identity in mapping.values()):
        raise ImportParseError("Roster membership cannot change for this competition")
    result: list[ResolvedTeam] = []
    allocated = set(selected)
    for team in candidate.teams:
        identity = mapping[team.source_id]
        if identity is None:
            new_id = uuid4()
            while new_id in allocated:
                new_id = uuid4()
            allocated.add(new_id)
            result.append(ResolvedTeam(team.source_id, team.name, new_id, True))
        else:
            result.append(ResolvedTeam(team.source_id, team.name, identity, False))
    return tuple(result)

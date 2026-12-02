# SPDX-License-Identifier: AGPL-3.0-only

"""Owner-confirmed sporting policy, separate from native-shaped match rules."""

from dataclasses import dataclass
from uuid import UUID

from django.db import transaction

from .exceptions import InvalidCompetition
from .models import Competition, CompetitionSportingPolicy
from .services import (
    _advance_source,
    _lock_owned_competition,
    _locked_competition,
    _require_editable,
)
from .snapshot_validation import (
    NATIVE_REFERENCE_POLICY,
    POLICY_FORMAT_VERSION,
    PolicyOrigin,
    RankingCriterion,
    SportingPolicy,
    SportingPolicyInput,
    validate_stored_policy,
)


@dataclass(frozen=True, slots=True)
class SportingPolicySnapshot:
    source_version: int
    policy: SportingPolicy | None


def _load_policy(competition: Competition) -> SportingPolicy | None:
    row = CompetitionSportingPolicy.objects.filter(competition=competition).first()
    if row is None:
        return None
    try:
        origin = PolicyOrigin(row.origin)
        criteria = tuple(RankingCriterion(item) for item in row.ranking_criteria)
    except ValueError as exc:
        raise InvalidCompetition("Invalid stored sporting policy") from exc
    return validate_stored_policy(
        SportingPolicy(
            row.format_version,
            origin,
            SportingPolicyInput(
                row.win_points, row.draw_points, row.loss_points, criteria
            ),
        )
    )


@transaction.atomic
def get_sporting_policy(
    *, actor_id: UUID, competition_id: UUID
) -> SportingPolicySnapshot:
    competition = _lock_owned_competition(
        actor_id=actor_id, competition_id=competition_id
    )
    return SportingPolicySnapshot(competition.source_version, _load_policy(competition))


def _store_policy(
    *,
    actor_id: UUID,
    competition_id: UUID,
    expected_source_version: int,
    policy: SportingPolicy | None,
) -> SportingPolicySnapshot:
    competition = _locked_competition(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
    )
    _require_editable(competition)
    clean = validate_stored_policy(policy) if policy is not None else None
    if clean == _load_policy(competition):
        return SportingPolicySnapshot(competition.source_version, clean)
    _advance_source(competition)
    if clean is None:
        CompetitionSportingPolicy.objects.filter(competition=competition).delete()
    else:
        configuration = clean.configuration
        CompetitionSportingPolicy.objects.update_or_create(
            competition=competition,
            defaults={
                "format_version": clean.format_version,
                "origin": clean.origin.value,
                "win_points": configuration.win_points,
                "draw_points": configuration.draw_points,
                "loss_points": configuration.loss_points,
                "ranking_criteria": [
                    item.value for item in configuration.ranking_criteria
                ],
                "updated_at": competition.updated_at,
            },
        )
    return SportingPolicySnapshot(competition.source_version, clean)


@transaction.atomic
def set_sporting_policy(
    *,
    actor_id: UUID,
    competition_id: UUID,
    expected_source_version: int,
    configuration: SportingPolicyInput,
) -> SportingPolicySnapshot:
    return _store_policy(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
        policy=SportingPolicy(
            POLICY_FORMAT_VERSION, PolicyOrigin.DECLARED, configuration
        ),
    )


@transaction.atomic
def select_native_reference_policy(
    *,
    actor_id: UUID,
    competition_id: UUID,
    expected_source_version: int,
) -> SportingPolicySnapshot:
    return _store_policy(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
        policy=SportingPolicy(
            POLICY_FORMAT_VERSION,
            PolicyOrigin.NATIVE_REFERENCE,
            NATIVE_REFERENCE_POLICY,
        ),
    )


@transaction.atomic
def clear_sporting_policy(
    *,
    actor_id: UUID,
    competition_id: UUID,
    expected_source_version: int,
) -> SportingPolicySnapshot:
    return _store_policy(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
        policy=None,
    )

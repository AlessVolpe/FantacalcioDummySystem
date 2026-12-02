# SPDX-License-Identifier: AGPL-3.0-only

"""Explicit, locked revision creation and private integrity-checked reads."""

from dataclasses import dataclass
from uuid import UUID

from django.db import transaction
from django.db.models import QuerySet

from .calendar import _as_inputs, _load_calendar
from .exceptions import CompetitionConflict, CompetitionNotFound, InvalidCompetition
from .imports.provenance import snapshot_evidence
from .lifecycle import _validate_locked
from .models import Competition, CompetitionRevision, Team
from .rules import _load_rules
from .scores import _score_inputs
from .services import _lock_owned_competition, _locked_competition, get_competition
from .snapshot_serialization import build_snapshot, snapshot_digest
from .snapshot_validation import SNAPSHOT_FORMAT_VERSION
from .sporting_policy import _load_policy
from .validators import (
    MAX_REASON_LENGTH,
    MAX_SOURCE_VERSION,
    CompetitionMetadata,
    CompetitionStatus,
    normalize_text,
)


class RevisionIntegrityError(RuntimeError):
    """Persisted revision integrity failed; callers must not execute it."""


def _snapshot_locked(competition: Competition) -> dict[str, object]:
    if not _validate_locked(competition).valid:
        raise CompetitionConflict("Competition is not valid for revision creation")
    rules = _load_rules(competition)
    if rules is None:
        raise CompetitionConflict("Competition rules are missing")
    return build_snapshot(
        competition_id=competition.id,
        metadata=CompetitionMetadata(
            competition.name, competition.season_start_year, competition.description
        ),
        teams=[
            (team.id, team.name)
            for team in Team.objects.filter(competition=competition)
        ],
        rounds=_as_inputs(_load_calendar(competition)),
        scores=_score_inputs(competition),
        rules=rules.configuration,
        rules_format_version=rules.format_version,
        preset=rules.preset,
        score_basis_confirmed=competition.score_basis_confirmed,
        policy=_load_policy(competition),
        import_evidence=snapshot_evidence(competition),
    )


def verify_revision(revision: CompetitionRevision) -> None:
    """Recompute v1 digest from JSONB; never hash PostgreSQL textual output."""
    snapshot: object = revision.snapshot
    if revision.format_version != SNAPSHOT_FORMAT_VERSION or not isinstance(
        snapshot, dict
    ):
        raise RevisionIntegrityError("Unsupported or invalid revision format")
    if (
        type(snapshot.get("format_version")) is not int
        or snapshot["format_version"] != revision.format_version
    ):
        raise RevisionIntegrityError("Revision format mismatch")
    parent = snapshot.get("competition")
    if not isinstance(parent, dict) or parent.get("uuid") != str(
        revision.competition_id
    ):
        raise RevisionIntegrityError("Revision competition mismatch")
    try:
        digest = snapshot_digest(snapshot)
    except InvalidCompetition as exc:
        raise RevisionIntegrityError("Invalid revision content") from exc
    if digest != revision.content_sha256:
        raise RevisionIntegrityError("Revision digest mismatch")


@dataclass(frozen=True, slots=True)
class RevisionFreezeResult:
    revision: CompetitionRevision
    created: bool


@transaction.atomic
def freeze_revision_result(
    *,
    actor_id: UUID,
    competition_id: UUID,
    expected_source_version: int,
    reason: str = "",
) -> RevisionFreezeResult:
    competition = _locked_competition(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
    )
    if competition.status not in (
        CompetitionStatus.DRAFT,
        CompetitionStatus.ACTIVE,
        CompetitionStatus.COMPLETED,
    ):
        raise CompetitionConflict("Archived competitions cannot create revisions")
    clean_reason = normalize_text(reason, field="reason", maximum=MAX_REASON_LENGTH)
    snapshot = _snapshot_locked(competition)
    digest = snapshot_digest(snapshot)
    revisions = CompetitionRevision.objects.filter(competition=competition)
    existing = revisions.filter(source_version=competition.source_version).first()
    if existing is not None:
        verify_revision(existing)
        if existing.content_sha256 != digest:
            raise RevisionIntegrityError(
                "Source content changed without a source version advance"
            )
        return RevisionFreezeResult(existing, False)
    last = revisions.only("revision_number").order_by("-revision_number").first()
    number = last.revision_number + 1 if last is not None else 1
    if number > MAX_SOURCE_VERSION:
        raise CompetitionConflict("Competition revision number exhausted")
    revision = CompetitionRevision.objects.create(
        competition=competition,
        revision_number=number,
        source_version=competition.source_version,
        format_version=SNAPSHOT_FORMAT_VERSION,
        snapshot=snapshot,
        content_sha256=digest,
        created_by_id=actor_id,
        reason=clean_reason,
    )
    return RevisionFreezeResult(revision, True)


def freeze_revision(
    *,
    actor_id: UUID,
    competition_id: UUID,
    expected_source_version: int,
    reason: str = "",
) -> CompetitionRevision:
    """Retain the existing domain interface for non-HTTP callers."""
    return freeze_revision_result(
        actor_id=actor_id,
        competition_id=competition_id,
        expected_source_version=expected_source_version,
        reason=reason,
    ).revision


def list_revisions(
    *, actor_id: UUID, competition_id: UUID
) -> QuerySet[CompetitionRevision]:
    """Metadata-only listing for pagination; load content through get_revision."""
    get_competition(actor_id=actor_id, competition_id=competition_id)
    return CompetitionRevision.objects.filter(
        competition_id=competition_id,
        competition__owner_id=actor_id,
        competition__owner__is_active=True,
        competition__owner__email_verified_at__isnull=False,
    ).defer("snapshot")


@transaction.atomic
def get_revision(
    *, actor_id: UUID, competition_id: UUID, revision_id: UUID
) -> CompetitionRevision:
    competition = _lock_owned_competition(
        actor_id=actor_id, competition_id=competition_id
    )
    try:
        revision = CompetitionRevision.objects.get(
            competition=competition, pk=revision_id
        )
    except CompetitionRevision.DoesNotExist as exc:
        raise CompetitionNotFound("Competition revision not found") from exc
    verify_revision(revision)
    return revision

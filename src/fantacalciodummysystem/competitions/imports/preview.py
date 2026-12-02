# SPDX-License-Identifier: AGPL-3.0-only

"""Stateless signed preview binding. Raw upload bytes are never retained."""

import hashlib
import json
from collections.abc import Mapping
from uuid import UUID

from django.core import signing

from ..exceptions import CompetitionConflict
from .candidate import ImportCandidate

PREVIEW_TTL_SECONDS = 900
PREVIEW_SALT = "fds.competition.import-preview.v1"


def binding(
    *,
    actor_id: UUID,
    competition_id: UUID,
    source_version: int,
    candidate: ImportCandidate,
    mapping: Mapping[str, UUID | None],
    plan: Mapping[str, object],
) -> dict[str, str | int]:
    mapping_bytes = json.dumps(
        {
            key: str(value) if value is not None else None
            for key, value in mapping.items()
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    plan_bytes = json.dumps(
        plan, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return {
        "format_version": 1,
        "actor_id": str(actor_id),
        "competition_id": str(competition_id),
        "source_version": source_version,
        "format": candidate.format.value,
        "source_sha256": candidate.source_sha256,
        "mapping_sha256": hashlib.sha256(mapping_bytes).hexdigest(),
        "plan_sha256": hashlib.sha256(plan_bytes).hexdigest(),
    }


def issue_token(value: dict[str, str | int]) -> str:
    return signing.dumps(value, salt=PREVIEW_SALT)


def verify_token(token: str, expected: dict[str, str | int]) -> None:
    if len(token) > 2048:
        raise CompetitionConflict("Invalid import preview")
    try:
        actual: object = signing.loads(
            token, salt=PREVIEW_SALT, max_age=PREVIEW_TTL_SECONDS
        )
    except signing.BadSignature as exc:
        raise CompetitionConflict("Invalid or expired import preview") from exc
    if actual != expected:
        raise CompetitionConflict(
            "Import preview no longer matches the confirmed source"
        )

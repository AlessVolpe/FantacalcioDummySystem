# SPDX-License-Identifier: AGPL-3.0-only

"""Deterministic properties and signed preview tests (locked test environment)."""

import time
from uuid import UUID

import pytest
from hypothesis import given
from hypothesis import strategies as st

from fantacalciodummysystem.competitions.exceptions import CompetitionConflict
from fantacalciodummysystem.competitions.imports.candidate import (
    MAX_U32,
    ImportCandidate,
    ImportFormat,
    exact_tenths,
)
from fantacalciodummysystem.competitions.imports.preview import (
    PREVIEW_TTL_SECONDS,
    binding,
    issue_token,
    verify_token,
)


@given(st.integers(min_value=0, max_value=MAX_U32))
def test_exact_tenths_roundtrip(value: int) -> None:
    assert exact_tenths(f"{value // 10}.{value % 10}") == value


def test_token_binds_actor_source_and_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    candidate = ImportCandidate(ImportFormat.JSON, "a" * 64, 2026, (), (), ())
    payload = binding(
        actor_id=UUID(int=1),
        competition_id=UUID(int=2),
        source_version=3,
        candidate=candidate,
        mapping={"a": UUID(int=4), "b": None},
        plan={"new_teams": 1},
    )
    token = issue_token(payload)
    verify_token(token, payload)
    for key, replacement in (
        ("actor_id", str(UUID(int=9))),
        ("competition_id", str(UUID(int=10))),
        ("source_version", 4),
        ("source_sha256", "b" * 64),
        ("plan_sha256", "c" * 64),
        ("mapping_sha256", "d" * 64),
    ):
        changed = dict(payload)
        changed[key] = replacement
        with pytest.raises(CompetitionConflict):
            verify_token(token, changed)
    with pytest.raises(CompetitionConflict):
        verify_token(token + "invalid", payload)
    # TimestampSigner stores seconds; advance the signer's clock beyond TTL.
    now = time.time()
    monkeypatch.setattr(
        "django.core.signing.time.time", lambda: now + PREVIEW_TTL_SECONDS + 2
    )
    with pytest.raises(CompetitionConflict):
        verify_token(token, payload)

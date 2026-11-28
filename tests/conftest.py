# SPDX-License-Identifier: AGPL-3.0-only

"""Bounded, repeatable property generation, with opt-in local exploration."""

from pathlib import Path

from hypothesis import settings
from hypothesis.database import DirectoryBasedExampleDatabase

settings.register_profile(
    "fds-ci", max_examples=100, derandomize=True, database=None, deadline=None
)
settings.register_profile(
    "fds-explore",
    max_examples=100,
    derandomize=False,
    database=DirectoryBasedExampleDatabase(Path(".hypothesis") / "examples"),
    deadline=None,
)
settings.load_profile("fds-ci")

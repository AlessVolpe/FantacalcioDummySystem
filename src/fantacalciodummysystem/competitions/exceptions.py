# SPDX-License-Identifier: AGPL-3.0-only

"""Domain failures independent of the HTTP transport."""


class CompetitionError(Exception):
    """Base class for expected competition service failures."""


class InvalidCompetition(CompetitionError):
    """Input is invalid."""


class CompetitionAccessDenied(CompetitionError):
    """The actor is not an active verified account."""


class CompetitionNotFound(CompetitionError):
    """The competition does not exist or is inaccessible to the actor."""


class CompetitionConflict(CompetitionError):
    """The requested operation conflicts with the current source state."""


class StaleSourceVersion(CompetitionConflict):
    """The expected source version does not match the persisted version."""

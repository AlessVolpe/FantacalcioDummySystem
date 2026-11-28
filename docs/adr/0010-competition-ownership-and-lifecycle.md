# ADR 0010: Seasonal competition ownership and lifecycle

**Status:** Accepted 2026-11-28; persistence and owner-scoped draft/archive
services introduced in milestone PR 1. Full activation/completion, revisions
and HTTP resources remain pending.

## Context

The research application reconstructs existing head-to-head competitions, not
an online fantasy game. A researcher must be able to register a league without
requiring every fantasy manager to have an FDS account. Season boundaries and
private access must be explicit before persistent data is introduced.

## Decision

A competition represents one league season and has a stable application-issued
UUID and exactly one owner (an existing FDS account). Teams have independent,
competition-local UUID identities; team names are not identity keys. Do not
require linked accounts or implement cross-season league identity, co-owners,
sharing roles or invitations in 0.3.0. Competitions and their child resources
are private; ownership is assigned server-side from the authenticated account.
Every read, write, import and revision lookup is scoped by ownership. Return
404 for inaccessible private objects, including foreign nested identifiers.
Administrative account privileges do not imply public API access to private
competitions.

Use draft, active, completed and archived states. A draft may be incomplete;
activation requires a complete calendar, roster, score matrix (pending scores
allowed) and confirmed rules/score basis. Completion requires finalized scores.
Corrections are explicit and audited by provenance/version changes; a completed
competition must be reopened before its source data can change. Archive is a
read-only state. Allow hard deletion only for drafts without revisions, under
the same transaction/lock used for creating revisions; otherwise retain the
competition and its snapshots. No ownership transfer or account deletion flow
is introduced; protect owner references against accidental cascades. Future
privacy/retention obligations require their own design, not an implicit promise
of indefinite retention.

## Consequences

The lifecycle is separate from native simulation readiness. Original calendar
validity does not imply generator compatibility. Only owner-scoped operations
are implemented initially; sharing and publication remain future decisions.
See [competition architecture](../architecture/competitions.md) for the service
and validation boundaries. This ADR refines ADR 0003 without changing its
immutability requirement.

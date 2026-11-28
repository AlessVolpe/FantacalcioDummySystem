# Competition management foundations (0.3.0)

**Status:** PR 1 introduces competition persistence and owner-scoped services.
Team, calendar, score, rule, revision, import and REST implementation remain
pending; the wider application contract below is the agreed design.
See [ADR 0010](../adr/0010-competition-ownership-and-lifecycle.md),
[ADR 0011](../adr/0011-competition-data-and-revisions.md) and
[ADR 0012](../adr/0012-authorized-competition-import.md).

## Scope

FDS owns seasonal competition data and its authorization, ingestion, validation
and immutable revisions. CRD owns match resolution, standings, calendar
permutation and statistical experiments. Support head-to-head league seasons
only. Squads, footballer ratings, cups/playoffs, league management across
seasons, multiple managers, public sharing and native execution are excluded.
Use the released [CRD v3.1.4 wire 1.0 contract](https://github.com/AlessVolpe/CentralRankingDogma/blob/v3.1.4/docs/integration/json-cli-v1.md)
as the design reference, without installing or executing CRD until 0.4.0.

## Logical source records

| Record | Required concepts and constraints |
| --- | --- |
| Competition | UUID, owner, name, optional description, season, lifecycle, source version and timestamps |
| Team | Application-issued UUID, competition, display name, optional source mapping; no account requirement |
| Round | Competition, league ordinal, positive Serie A matchday; both unique within competition, mapped days strictly increasing |
| Fixture | Round, directed home and away team UUIDs, distinct teams belonging to the competition |
| Score | Round/team unique key; exact unsigned integer tenths, FINAL or PENDING; independent of fixture and opponent |
| Rules | Complete versioned scoring configuration, explicitly selected effective preset or custom values |
| Import provenance | Source format/version, source digest, import time/actor, mapping and score-basis decisions, source observations where retained |
| Revision | UUID, competition, monotonic revision number, source version, format version, self-contained JSONB, digest, creation metadata |

Prefer ordinary Django models and constraints, using transactional services for
cross-record invariants. Model and migration choices are reviewed in their
respective PRs. All cross-competition references must fail closed; constraints
and service validation are complementary. Team names may not be used as foreign
keys. Duplicate display names require explicit disambiguation in import mapping.
Renames retain UUID identity. A roster may be edited in draft; changes affecting
existing calendars or scores must be atomic and validated, never cascade away
historical input silently. Revisions retain the roster and names as frozen.

```mermaid
erDiagram
    ACCOUNT ||--o{ COMPETITION : owns
    COMPETITION ||--o{ TEAM : registers
    COMPETITION ||--o{ ROUND : schedules
    ROUND ||--o{ FIXTURE : contains
    TEAM ||--o{ FIXTURE : home
    TEAM ||--o{ FIXTURE : away
    ROUND ||--o{ SCORE : records
    TEAM ||--o{ SCORE : earns
    COMPETITION ||--o| RULES : configures
    COMPETITION ||--o{ REVISION : freezes
    COMPETITION ||--o{ IMPORT_PROVENANCE : records
```

## Authorization and lifecycle

All owner-facing operations use authenticated sessions, CSRF for unsafe
requests, explicit input fields and owner-scoped querysets. Never accept owner
or server-generated UUID assignment from an untrusted create payload. Scope
nested IDs to both the parent competition and authenticated owner. Unauthorized
objects are indistinguishable from missing objects (404); anonymous protected
requests follow the existing 403 contract. No public or staff bypass endpoints.

| State | Allowed behavior |
| --- | --- |
| Draft | Edit incomplete source data; validate or freeze only complete snapshots; delete only when no revision exists |
| Active | Edit valid source data and update scores, freeze valid revisions, complete when all scores are final |
| Completed | Read and freeze valid revisions; explicitly reopen before corrections |
| Archived | Read retained data and revisions; no source edits, imports or hard deletion |

Allow draft to active, active to completed, completed to active (correction),
and archive from any non-archived state. Only drafts without revisions may be
physically deleted. Lock the aggregate for state transitions, edits, import
application, revision creation and deletion; check the expected source version
before committing. Do not rely on client timestamps or Django model validation
alone. Define stable 409 conflict responses for stale versions or state conflicts
and existing validation responses for malformed fields. Source version increases
only on a committed source/lifecycle change; revision creation itself does not
change source content. Final endpoint shapes and concurrency tokens belong to
implementation PRs and must be documented in OpenAPI.

## PR 1: persistence and ownership

`Competition` uses an application-issued UUIDv4 and protected owner reference.
The starting year is an integer; `season_label` derives `YYYY/YYYY+1`.
The earliest supported season is 1988/1989, based on
[Riccardo Albini's account of the first Serie A league](https://www.fantacalcio.it/blogs/esclusive/30_11_2012/come-inventai-il-fanta-calcio-intervista-a-riccardo-albini-165805)
and the [original league's archive](https://fantagocciadoro.altervista.org/history.htm).
The database permits 1988–9998; the service permits at most the UTC current
calendar year plus one, capped at 9998, to allow preparation for the next
season without changing migrations annually. These are application bounds,
not a claim that data are available for every supported season.

Names are 1–150 Unicode characters after trimming; optional descriptions are
limited to 2,000 characters. Duplicate names are allowed even for one owner and
season. Reject invalid Unicode and embedded NULs at the service boundary.
The database enforces nonempty name, field lengths, season bounds, positive
source versions, lifecycle vocabulary and archive timestamp consistency.

Create only drafts, initially at source version 1. PR 1 provides owner-scoped
list/read, draft creation and metadata editing, archive, and draft deletion.
The full transition policy is defined now; activation, completion and reopening
are not exposed until complete domain validation exists. A draft's season can
be corrected before activation. Archived competitions are terminal and readable.
No REST resource or competition admin registration is introduced.

Call services with a trusted authenticated actor UUID (never an owner ID chosen
by an untrusted payload). Check the actor's persisted active/verified state.
Queries filter on owner; missing and foreign IDs raise the same domain failure.
There is no staff or superuser bypass. The list service returns an ordered
owner-scoped queryset for read-only use by future pagination; application
callers must not mutate it directly.

All mutations are atomic and lock the account row before the competition row.
The account lock coordinates writes with account disablement. Subsequent child
services must preserve this lock order. Require the expected positive source
version on update, archive and delete; compare it after acquiring the lock.
Reject stale or exhausted versions without mutation. A normalized no-op does
not modify timestamps or increment the version. Map domain access, not-found,
validation and conflict errors to the established HTTP conventions in PR 5.

`CompetitionLifecycleEvent` records creation and state transitions with actor,
previous/new state, source version, UTC timestamp and an optional reason (up to
500 characters). Creation is version 1; later transitions occupy unique source
versions and may have gaps due to ordinary metadata changes. Source and event
writes commit or roll back together. Events are append-only through application
services; there is no independent event update/delete interface. This is not a
privileged database tamper-proof log. Permitted hard deletion of a draft removes
its events with it; this differs from immutable research revisions in PR 4.
The revision model does not yet exist, so PR 4 must add the no-revisions deletion
check under the same aggregate lock and protect revision parent references before
exposing snapshot creation. No other lifecycle operations bypass that lock.

## Snapshot invariants

A complete source snapshot is distinct from a draft and from a simulation-ready
snapshot. Check the CRD v3.1.4 contract before freezing:

- Even roster of 2–20 unique team UUIDs, nonempty names of at most 255 UTF-8
  bytes, and no invalid Unicode or embedded NULs.
- 1–80 rounds, unique positive mapped Serie A matchdays in strictly increasing
  order; explicit league ordinals separate from mapped days. Do not infer days
  by league-round offsets. For this scope, require contiguous league ordinals
  starting at one, while mapped Serie A days may have gaps.
- Exactly one fixture participation per team per round; directed fixtures have
  distinct known home/away UUIDs. No cross-competition references.
- Exactly one score for each team and mapped round. Use integer tenths within
  the unsigned 32-bit range and explicit FINAL/PENDING. A pending value must
  be zero; a finalized zero is valid. For user-facing decimal input, parse
  exact Decimal values or decimal text, reject lossy rounding and non-finite
  values, and never use binary floating arithmetic to convert to tenths.
- Complete rule configuration or a confirmed explicitly selected preset,
  recorded with its effective values/version. Validate constraints against
  the native reference. An unconfirmed imported score basis blocks a usable
  snapshot until resolved; do not apply home advantage twice.

A valid historical schedule can still fail CRD generation constraints. Do not
replicate generator feasibility or claim native validation in this milestone.
Likewise, the maximal finalized prefix stops at the first round containing any
pending score; later final scores do not extend it. Actual resolution and
simulation readiness are native integration responsibilities.

## Revisions and provenance

Store a self-contained FDS snapshot envelope with versioned schema, teams,
rounds, fixtures, scores, effective rules and research-relevant provenance.
Separate transport metadata and reported provider outcomes from native inputs.
No mutable foreign record may be needed to reconstruct the historical native
input. Freeze explicitly in a locked transaction; reject invalid/incomplete
source data. Revision numbers are competition-local, unique and monotonic.
A correction produces a new source version and may produce a new revision;
never updates a previous snapshot. Archive does not destroy revisions.

Proposed canonical format for v1: UTF-8 JSON, sorted object keys, compact
separators, no non-finite numbers, no binary floats for scores/rules; order teams
by UUID bytes, rounds by league ordinal, fixtures by home/away UUID, and scores
by mapped matchday and team UUID. Specify exact encoding, included fields and
provenance normalization in the revision PR, then record SHA-256 of the
canonical bytes. Use an independently versioned canonicalization contract;
do not derive digest from JSONB's arbitrary storage ordering. The digest is an
integrity/reproducibility aid, not proof of authenticity or an authorization key.

Enforce snapshot immutability in ordinary database operations as well as
services. A database trigger or equivalently tested mechanism should reject
updates/deletes of revision rows; protect parent references. Do not claim that
application-level read-only serializers or JSONB alone provide immutability.
Production role separation remains deferred to deployment. Future retention or
lawful erasure requires an explicit policy and controlled migration/operations.

## Integration and API

Use the existing JSON-only DRF resources, page-number pagination and Problem
Details convention. Maintain the ordinary 16 KiB limit; imports have separate
bounded handling. Extend generated OpenAPI with explicit cookie and CSRF
requirements, authorized resource lookup, conflicts and safe validation errors.
Never expose raw private request values, source links or internal exception
messages in logs or errors. Use the [import contract](competition-import.md)
for provider-specific mapping and preview/application behavior.

When a migration adds a table, extend both the explicit allowlist in
`scripts/integration_guard.py` and application-data emptiness checks in
`tests/integration/conftest.py` in the same PR. Preserve the marker, owner,
role, distinct identity and advisory lock checks. Do not use an unrestricted
metadata-derived allowlist or run tests against development/production data.

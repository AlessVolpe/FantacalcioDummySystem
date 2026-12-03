# Competition management acceptance: 0.3.0

**Status:** planned verification, not execution evidence. The application
remains 0.2.0 until the release closure PR. The baseline is the published
[v0.2.0](https://github.com/AlessVolpe/FantacalcioDummySystem/releases/tag/v0.2.0)
release and its [acceptance record](backend-0.2.0.md).

## Milestone boundaries

Follow the [roadmap](../roadmap.md), [competition architecture](../architecture/competitions.md)
and [historical import contract](../architecture/competition-import.md).
CRD v3.1.4/wire 1.0 guides domain compatibility; executable integration and
native verification are 0.4.0 work. No ranking, generation or experiment
execution is implemented in Python.

| PR | Required verification before merge |
| --- | --- |
| 0 | ADRs, reference import layout, roadmap, release evidence and acceptance plan reviewed; documentation-only diff |
| 1 | Ownership, private scope, lifecycle, guarded migrations, existing account preservation, rejected unsafe database configurations |
| 2 | Team UUID stability, round mapping, directed fixtures, participation, cross-competition and uniqueness constraints |
| 3 | Exact tenths and range, pending/final zero distinction, complete score matrix, rule shape and semantic bounds |
| 4 | Canonical snapshot determinism, version/digest, atomic freeze, immutable rows, preserved historical names/scores, concurrency and archive/delete races |
| 5 | Owner-only resources and nested lookups, no privilege bypass, CSRF, input limits, conflict/error responses, bounded pagination and OpenAPI drift |
| 6 | Canonical JSON and synthetic provider XLSX fixtures, exact parsing and safe limits, preview/apply mapping, stale versions, rollback, re-import and provenance |
| 7 | All above, fresh/forward migration preservation, deterministic property tests, authorization regression matrix, combined coverage and security review |
| 8 | Actual local/CI evidence, changelog/roadmap, version-only metadata consistency, automatic exact-commit source prerelease |

## PR 1 verification procedure

Run database-free validation and deterministic property tests using
`uv run --locked pytest tests/competitions --hypothesis-profile=fds-ci`.
Run the guarded PostgreSQL suite using the commands in the
[backend acceptance record](backend-0.2.0.md). The initial migration adds
`competitions_competition` and `competitions_competitionlifecycleevent`.
Both tables must be in the explicit allowlist and emptiness check, including
when already migrated locally. Do not reset or create a development database
for tests. The forward-upgrade test reaches the complete account-only 0.2.0
schema in the isolated temporary schema before migrating the competition app,
and verifies account and session-generation preservation.

Integration tests cover owner and staff isolation, current account eligibility,
normalized no-op updates, invalid/stale inputs, archive/delete behavior, owner
protection, event atomicity, actual SQL checks, version exhaustion and a bounded
concurrent archive race. The migration drift check remains mandatory. Record
actual local and CI results after execution; this procedure does not attest
that the new tests have passed.

## PR 2 verification additions

Verify the G4 season boundary: 1988/1989 and 2003/2004 permit 34 rounds and
matchdays but reject 35; 2004/2005 and later permit 38 but reject 39. The pure
validator must accept gaps and a synthetic 10-team, 35-round schedule mapped to
Serie A days 4–38 (175 directed fixtures). No private workbook is committed.
Test draft odd rosters, the 20-team cap, stable UUIDs and duplicate names,
name UTF-8 byte limits, explicit clearing before structural roster/season
changes, stale writes and no-op replacement. Verify round/fixture identity
preservation, mapping shifts, direct SQL-level constraint violations via ORM,
trigger-derived participation cleanup and cross-role duplicate races.
Exercise ownership isolation, terminal archives, draft cascade deletion,
rollback after a failed fixture insertion and a concurrent aggregate write.
Forward upgrade must preserve PR 1 competition and lifecycle records, not only
account records. Verify raw PostgreSQL constraints/triggers with integration
tests as migration state drift checks cannot attest to their runtime behavior.

## PR 3 verification additions

Verify exact decimal conversion, UInt32 cell and per-team totals, pending/final
zero distinction and conservative home bonus capacity. Verify default and custom
rules including disabled values, malformed thresholds, cross-competition score
FKs, score uniqueness, pending initialization on assignment and forward upgrade.
Test final correction history and rollback, stale versions, ownership, archived
and completed restrictions, pending-only calendar reconciliation, final score
remapping protection, activation/completion/reopening and finalized-prefix
reports. Keep both strict type checkers mandatory. Do not execute CRD yet.

## PR 4 verification additions

Verify canonical JSON golden bytes and SHA-256, permutation invariance, directed
fixture sensitivity, final versus pending zero, Unicode, numerical types,
size/depth limits, and explicit sporting policy including unknown and unsupported
configurations. Verify same-version idempotency, same-digest different versions,
source version and historical name preservation, read integrity, draft deletion
protection, archive retention, direct ORM/SQL UPDATE and DELETE rejection,
policy SQL constraints, rollback, concurrent freeze and freeze/delete races.
Forward upgrade preserves PR 3 confirmed rules and finalized scores without
creating revisions or assuming a sporting policy. Extend both guarded table
lists and retain both strict type checkers. Native execution is deferred.

## PR 5 HTTP acceptance additions

Verify the complete competition route inventory against the generated OpenAPI
schema, all protected operations anonymously, session CSRF and private nested
lookups (including staff accounts). Reject invalid or missing expected-version
headers, unknown/coerced input fields and unsupported query parameters. Check
409 stale-version errors, rollback and same-version no-ops; bigint versions
and identifiers must be transported as exact decimal strings. Verify ordinary
16 KiB and selected aggregate 256 KiB boundaries with maximum-size synthetic
calendars and score batches; preserve duplicate-key and nonfinite rejection.
Exercise end-to-end manual entry, lifecycle, correction audit, revision freeze
201/200 idempotency, exact canonical bytes and digest, archive reads and protected
deletion. Concurrent HTTP freeze requests must return one 201 and one 200
with the same revision identity. Generate the canonical OpenAPI file against
the locked environment and verify schema drift before merging. See the
[HTTP resource contract](../architecture/competition-api.md).

## Property and integration strategy

Use the existing deterministic `fds-ci` and exploratory `fds-explore` profiles.
Database-free properties should exercise score conversions and boundaries,
valid and malformed rosters/rounds, permutation of input ordering without
changing canonical snapshot bytes, duplicate/missing scores, fixture direction,
non-finite/invalid input and finalized-prefix behavior. Do not duplicate CRD's
algorithm tests or claim generator compatibility. Persist minimized failures as
regression cases. Use guarded PostgreSQL tests for constraints, ownership,
row locking, concurrent mutations, stale source version detection, immutable
revision enforcement and rollback. Use controlled concurrent tests with timeouts
rather than relying on thread scheduling alone. Extend explicit table allowlists
and emptiness guards in each migration PR; preserve all existing safety checks.
Verify forward upgrades from the released account-only schema without touching
public development data, then verify fresh migrations and idempotency.

## Security and import review

Repeat the relevant Django deployment checks and selected OWASP ASVS review
areas from the backend baseline, not an assertion of certification. Extend
object-level authorization and cross-owner isolation tests to every read,
write, nested resource, revision and import action, including guessed UUIDs,
staff accounts, archived state, anonymous and CSRF failure paths. Review bounded
upload handling, ZIP/XML attacks, formula/link non-execution, private source
metadata, safe errors and dependency licensing/audits. No real user workbook,
league URL, credentials or names should appear in committed fixtures.

## PR 7 consolidated review

See the separate [competition security review](competition-security-review-0.3.0.md)
for the pinned PR 6 baseline, selected threat model, reproduced parser defects,
remediation and consolidated test additions. Preserve both deterministic and
exploratory profiles, guarded PostgreSQL migration/concurrency checks and
independent manual-versus-import sporting-input equivalence. Treat the review's
focused parser results as limited execution evidence; full locked local/CI
results and final release acceptance remain to be recorded.

## Release evidence

Run the same locked Ruff, strict mypy and Pyrefly, Django checks, OpenAPI drift, database-free
and PostgreSQL integration suites as in the backend acceptance record. Preserve
all seven required checks and the combined coverage reports on Linux and Windows.
Record actual test counts, statement and branch-destination counts, missing
coverage and relevant limitations. Compare against 292 tests and 98% combined
coverage from 0.2.0, without imposing a numerical coverage gate. Record exact
implementation and release revisions, workflow IDs and artifact references;
CI logs and artifacts have retention limits. Confirm all acceptance rows above
using actual evidence before bumping the application to 0.3.0.

Deferred: native execution/validation, experiments, frontend, collaboration,
publication, automated provider synchronization, operational deployment and
external security assessment. Record any new limitations and unfinished
acceptance criteria explicitly; do not mark implementation complete solely
because its planned model or API exists.

# Competition management acceptance: 0.3.0

**Status:** implementation acceptance complete; release-commit verification and
source prerelease publication pending the automatic closure workflow. This
record preserves the implementation evidence separately from the original
verification procedure. The prior baseline is the published
[v0.2.0](https://github.com/AlessVolpe/FantacalcioDummySystem/releases/tag/v0.2.0)
release and its [acceptance record](backend-0.2.0.md).

## Milestone boundaries

Follow the [roadmap](../roadmap.md), [competition architecture](../architecture/competitions.md)
and [implemented historical import contract](../architecture/competition-import-v1.md).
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
focused parser results as limited execution evidence; full locked verification
is recorded below for the merged implementation candidate.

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

## Acceptance evidence

### Implementation baseline and PRs

Implementation candidate: [`c8c1e9c9bb4d5a138baaded3bc36e42936d5344d`](https://github.com/AlessVolpe/FantacalcioDummySystem/commit/c8c1e9c9bb4d5a138baaded3bc36e42936d5344d),
main after [PR #24](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/24), merged on 2026-12-03 at 01:12 UTC.
All seven required checks passed on that exact revision. Application metadata
was still 0.2.0; the automatic release publication job was correctly skipped.

| PR | Merged deliverable | Implementation evidence |
| --- | --- | --- |
| [#16](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/16) | Architecture and housekeeping | ADRs 0010–0012 and scope recorded |
| [#17](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/17) | Ownership and persistence | Owner-scoped aggregate, lifecycle and migrations |
| [#18](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/18) | Teams and calendar | UUID stability, round mapping, constraints and races |
| [#20](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/20) | Scores and rules | Exact tenths, capacity, lifecycle, corrections and rollback |
| [#21](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/21) | Revisions and policy | Canonical bytes/digest, same-version reuse, immutability and races |
| [#22](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/22) | REST resources | Route contract, CSRF, authorization, error and version semantics |
| [#23](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/23) | Historical imports | Supported formats, preview/apply, mapping, reconciliation and evidence |
| [#24](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/24) | Consolidated verification | Adversarial properties, authorization inventory, independent reconstruction, fresh/forward migration and controlled races |

CI-only dependency maintenance [#19](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/19) is not a separate
competition implementation PR.

### Required checks

| Required check | Result | Exact job |
| --- | --- | --- |
| Python quality (Linux) | Passed | [143923960412](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/47009675028/job/143923960412) |
| Python quality (Windows) | Passed | [143923960773](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/47009675028/job/143923960773) |
| Dependency audit (Linux) | Passed | [143923960521](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/47009674910/job/143923960521) |
| Dependency audit (Windows) | Passed | [143923960087](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/47009674910/job/143923960087) |
| Secret scanning | Passed | [143923960471](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/47009674910/job/143923960471) |
| Scoped commit validation | Passed | [143923960345](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/47009674950/job/143923960345) |
| Release metadata validation | Passed | [143923961227](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/47009675093/job/143923961227) |

### Implementation acceptance matrix

| Criterion | Evidence/status |
| --- | --- |
| Locked environment, Ruff, mypy and Pyrefly | Passed in both quality jobs; 133 mypy source files, zero Pyrefly errors (one suppression) |
| Database-free regression and deterministic properties | Passed; 528 tests per CI platform |
| Exploratory Hypothesis profile and local system checks | Maintainer marked passed in PR #24 verification checklist |
| Guarded PostgreSQL, fresh/forward migrations, preservation and idempotency | Passed in both 159-test integration suites |
| Private HTTP operations, CSRF, account eligibility and nested ownership | Passed in both suites, including the consolidated route inventory tests |
| Historical input validation and independent reconstruction | Passed; JSON/XLSX, bounded adversarial inputs and 10-team/35-round manual-versus-import equivalence |
| Transaction and concurrency guarantees | Passed; 12 controlled import race scenarios, immutable revisions and rollback tests |
| OpenAPI schema consistency | Passed in both quality jobs |
| Security review and remediation | Four reproduced findings addressed in PR #24; see separate review and residual risks |
| Combined coverage | 95% rounded on both platforms; 95.10% in maintainer local XML |
| Implementation acceptance | Complete |
| Exact release-commit verification, tag and publication | Pending automatic workflow after closure merge |

### Reproducible baseline

| Metric | Linux | Windows |
| --- | ---: | ---: |
| Database-free tests passed | 528 | 528 |
| PostgreSQL integration tests passed | 159 | 159 |
| Total tests passed | 687 | 687 |
| Strict mypy source files checked | 133 | 133 |
| Application statements | 4092 | 4092 |
| Executed statements | 3956 | 3956 |
| Missing statements | 136 | 136 |
| Statement coverage | 96.68% | 96.68% |
| Branch destinations | 972 | 972 |
| Partial branches | 110 | 110 |
| Combined coverage (CI rounded) | 95% | 95% |

The exact CI job logs identify Python 3.13.18 on Linux and 3.13.17 on Windows,
with pytest 9.2.0. Both jobs use the locked environment and the deterministic
`fds-ci` profile, then append the guarded PostgreSQL suite to the same coverage
run. The maintainer marked all local verification items passed in PR #24;
exact local test counts were not supplied. The supplied final local XML
(Coverage.py 7.17.5) reports 3956/4092 statements and 860/972 branch destinations,
i.e. 96.68% statement, 88.48% branch-destination and 95.10% combined coverage.
The local branch-destination count is not inferred from the rounded CI totals
or the count of partial branches. The 112 missed local destinations and 110 CI
partial branches are different metrics. The previous released 0.2.0 baseline
had 292 passing tests and 98% combined coverage (rounded); PR 7 improved the
post-PR 6 local-comparable baseline from 93.22% to 95.10%. No numerical coverage
gate or coverage exclusion was added. See the security review for the focused
coverage comparison and limitations.

The [implementation quality workflow](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/47009675028)
produced the following XML/HTML artifacts:

| Platform | Artifact name | Artifact ID |
| --- | --- | ---: |
| Linux | `backend-coverage-ubuntu-latest-1` | [15672544089](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/47009675028/artifacts/15672544089) |
| Windows | `backend-coverage-windows-latest-1` | [15672199909](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/47009675028/artifacts/15672199909) |

Both archives were listed as available when the evidence was collected on
2026-12-03. The job logs establish the CI totals above; the post-merge XML
archives have not been independently compared here. Artifact retention is 14
days and logs are also subject to retention; preserve the identifiers and
numerical evidence separately. Uncovered defensive and parser paths remain
possible future regression opportunities, not evidence of additional defects.

### Release closure

This closure changes documentation and the application version plus its locked
editable package entry to 0.3.0, without changing runtime behavior, dependency
versions, migrations, API v1, snapshot v1, import formats or the release workflow.
Follow [the automatic release procedure](../releasing.md). After merge, the
version-increase workflow must run the reusable quality, security and commit
checks on the exact merge commit, then create the lightweight `v0.3.0` tag
and publish its GitHub source prerelease. Do not manually create the tag.

The closure merge SHA, reusable workflow results, tag target and publication
date cannot be recorded before the workflow runs. Verify them after merge and
record them in a subsequent documentation-only reconciliation, without moving
the published tag or bumping the version again. Until then this record attests
to implementation acceptance, not successful release publication.

### Deferred work

Native execution and provider compatibility, experiment orchestration,
frontend, collaboration, publication and deployment remain out of scope. The
next milestone is 0.4.0: review the actual target CRD release/artifact, wire
contract and sporting-policy compatibility before implementing the adapter.
Residual security risks (operational resource limits, production DB roles,
retention, external assessment) remain documented in the separate review.

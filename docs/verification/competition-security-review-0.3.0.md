# Competition verification and security review: 0.3.0 PR 7

**Status:** source review and remediation merged in PR #24; full implementation
verification passed on Linux and Windows. This is a selected application-level
security review, not external penetration testing or ASVS certification.
See the [acceptance record](competition-0.3.0.md) for closure and publication
status. The PR 7 baseline and focused execution evidence below are historical.

## Reviewed baseline and scope

Baseline: `1d91fb00b5675545b131887f3b38aec0ffdf0aca` (main after PR #23).
The tracked-source archive identifies that exact revision. The Linux and Windows
coverage archives are from quality workflow [46959368933](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/46959368933).

Review the competition domain, HTTP boundary, import format readers,
reconciliation, signed preview, evidence projection, revision serialization,
account eligibility, aggregate locking, migrations and corresponding tests.
Retain the existing [acceptance plan](competition-0.3.0.md),
[historical import contract](../architecture/competition-import-v1.md) and
[backend security review](backend-0.2.0.md). Use the Django deployment checklist
and the selected OWASP ASVS 5.0.0 areas recorded in the backend baseline as
review references. Do not treat coverage as proof of correctness.

### Baseline evidence

| Metric | Linux | Windows |
| --- | ---: | ---: |
| Database-free tests passed | 475 | 475 |
| PostgreSQL integration tests passed | 134 | 134 |
| Total tests passed | 609 | 609 |
| Executed statements / statements | 3898 / 4086 | 3898 / 4086 |
| Covered branch destinations / destinations | 815 / 970 | 815 / 970 |
| Statement coverage | 95.40% | 95.40% |
| Branch-destination coverage | 84.02% | 84.02% |
| Combined coverage (unrounded) | 93.22% | 93.22% |
| Artifact ID | 15646099361 | 15647732107 |

Both XML reports have identical per-file line and branch records; the 188
missed statements and 155 missed branch destinations are distinct counts.
Coverage.py reports 143 partial branches and rounds the combined rate to 93%.
Compare to the 292-test, 98%-combined baseline in 0.2.0. No coverage gate is
introduced; investigate untested security and integrity paths first.

| Selected baseline module | Statement | Branch destinations |
| --- | ---: | ---: |
| `imports/xlsx_package.py` | 84.19% | 68.75% |
| `imports/json_format.py` | 77.27% | 64.71% |
| `imports/candidate.py` | 92.15% | 78.85% |
| `imports/multipart.py` | 75.00% | 58.82% |
| `api/v1/competitions/import_views.py` | 89.57% | 64.29% |
| `imports/reconciliation.py` | 94.85% | 66.67% |
| `imports/provenance.py` | 94.44% | 70.00% |

## Threat model

Assets: private league names and identities, historical directed calendars and
scores, rules and policy, import evidence, revisions, authentication/session
state, database integrity and service availability. Trust boundaries: client to
HTTP server, untrusted upload bytes to parsers, candidate to domain service,
account and competition locks to PostgreSQL, persisted data to canonical export.

Assume anonymous callers, ordinary authenticated owners, authenticated foreign
accounts including staff/superusers, stale or concurrent clients, and malformed
or malicious source files. A database operator capable of privileged DDL or
trigger changes is outside the application immutability boundary. The owner is
trusted to confirm historical score basis and source authorization, not to
supply structurally valid data without validation.

| Threat | Control / review target |
| --- | --- |
| Unauthorized parent and nested object access | Default authenticated DRF policy; actor eligibility; owner-scoped lookups; generic not-found; no administrative bypass |
| Cross-origin writes and session replay | Existing session and CSRF controls; cross-origin and missing-token regression tests; account state recheck |
| Input tampering or preview replay | Strict fields, source SHA-256, actor/competition/version/mapping/plan token binding, expiry, explicit confirmations |
| ZIP/XML or multipart ambiguity | Exact framing, bounded sizes, member and relationship allowlists, hardened XML, no formula or external workbook execution |
| Resource exhaustion | Application byte/shape limits and cooperative parsing deadline; deployment request/worker limits still required |
| Concurrent writes and historical corruption | Account-first locking, expected source version, explicit finalized correction records, transaction rollback |
| Research evidence drift | Explicit team mapping, current-evidence projection, immutable revisions, canonical JSON and digest checks |
| Sensitive error disclosures | Fixed domain Problem Details responses, no-store, private source bytes and URLs not retained |
| Unsafe test/database operation | Marked dedicated database, restricted role, table allowlist, empty checks, advisory lock, private-schema migration tests |
| Supply-chain compromise | Locked dependencies, existing audits and secret scanning; no additional dependencies in PR 7 |

## Findings and remediation

Severity describes the demonstrated application impact, not a CVSS or external
exploitability rating. No claim is made that every vulnerability has been found.

| ID | Severity | Finding | Remediation / regression |
| --- | --- | --- | --- |
| FDS-030-01 | Medium | A corrupt DEFLATE stream can raise `zlib.error` outside the XLSX preflight exception translation. Malformed accepted-size input may produce an unexpected server failure rather than a controlled rejection. | Translate the specific decompression error into `ImportParseError`; corrupt-stream regression. |
| FDS-030-02 | Medium | An unknown XML encoding raises `LookupError` from the XML reader outside the expected error translation. | Catch the exception at the XML parsing boundary; reject unknown encoding; HTTP test checks private validation error and unchanged source. |
| FDS-030-03 | Low | Outer multipart Content-Type defects are not checked, permitting duplicate boundary parameters or malformed parameters despite strict part header handling. | Reject standard-library header defects before extracting the boundary; duplicate/malformed header regression cases. |
| FDS-030-04 | Low | An OOXML manifest override for an unsupported part can pass the content-type comparison when both the mapping lookup and missing attribute yield `None`. | Require explicit part membership in the type allowlist before matching the type; two relationship-part manifest regression cases. |

The first two findings concern input handling/availability, not evidence of
code execution, unauthorized reads or a data breach. The third is parser
strictness, not a demonstrated HTTP smuggling or CSRF bypass. The fourth is
an allowlist validation defect, not a demonstrated external resource fetch.
All four have focused remediations, with no format-version, schema, native
wire, dependency or migration changes.

## Consolidated verification additions

- Extend deterministic and exploratory Hypothesis profiles with bounded exact
  decimal/exponent, noninteger JSON, pending score, duplicate source record,
  malformed byte and multipart byte-preservation properties. Add targeted
  malformed ZIP and XML regression cases, custom configuration and policy
  validation, and multipart rejection cases. The property suite does not
  assert a universal parser runtime bound or substitute for coverage-guided
  fuzzing infrastructure.
- Use the independent HTTP operation inventory to exercise every scoped
  read/write against a foreign normal or privileged account and every scoped
  mutation without CSRF. Check nested foreign identities and ensure rejected
  requests do not advance the source or create history.
- Reconstruct a synthetic 10-team, 35-round (175-fixture, 350-observation)
  historical competition through multipart XLSX import, rules/policy selection,
  activation, an intermediate revision, re-import, completion and archival.
  Compare to independent manual entry constructed from the expected synthetic
  schedule. Compare sporting fields using a one-to-one name mapping rather
  than generated UUID equality; preserve directed fixtures and exact status
  and values. Verify both exported canonical digests and archived bytes.
- Verify that a manual finalized-score correction removes affected projected
  import evidence and reported results without changing the historical record
  or a previously frozen revision.
- Exercise imports against imports, score correction, freeze, activation,
  deletion and account eligibility changes in both serial orders with two
  separate database sessions. Hold the first transaction and verify actual
  PostgreSQL blocking using `pg_blocking_pids`, with bounded waits and SQL
  statement timeouts. Verify outcome, exact source versions, observations,
  correction/revision history and deletion. The eligibility test models an
  account state write at the database boundary, not a full admin HTTP flow.
- Exercise direct fresh migration to all graph leaves in a separate private
  schema, in addition to the staged forward upgrade from 0.2.0. Verify the
  complete expected table set and migration idempotency, then roll back.
  Preserve existing integration guard checks and deployment-check tests.

## Execution evidence for the candidate

The standalone import format test module was executed against the baseline
source with the new regression cases: 76 passed, seven failed as expected
(two escaped exceptions, three accepted malformed outer multipart headers,
and two accepted malformed manifest overrides). On the remediated source,
all 83 passed. Python 3.13.5, openpyxl 3.1.5, defusedxml 0.7.1 and pytest 9.0.2
were available in the isolated review environment. The pytest version differs
from the locked version, and this standalone run excludes the project
conftest and Django setup. This is focused regression evidence only.

The uploaded repository archive permits patch application and compilation
checks. Locked dependency resolution is unchanged. The review environment
cannot download missing locked dependencies (DNS failure) and lacks Django,
Hypothesis, PostgreSQL and the strict type-checking tools. Therefore the
full property, HTTP, migration and concurrency tests, strict lint/type checks,
OpenAPI drift and combined coverage were not independently executed in that
review environment. The maintainer subsequently marked the full local
verification checklist passed in PR #24; the exact merged implementation was
also verified by both CI platforms, as recorded below and in the acceptance record.

### Maintainer-supplied local coverage

The maintainer supplied combined coverage XML and HTML reports on December 2,
2026, following the initial remediation and the subsequent tests-only coverage
expansion. The final report uses Coverage.py 7.17.5.

| Metric | Post-PR 6 baseline | PR 7 initial | PR 7 follow-up |
| --- | ---: | ---: | ---: |
| Executed statements / statements | 3898 / 4086 | 3934 / 4092 | 3956 / 4092 |
| Covered branch destinations / destinations | 815 / 970 | 840 / 972 | 860 / 972 |
| Statement coverage | 95.40% | 96.14% | 96.68% |
| Branch-destination coverage | 84.02% | 86.42% | 88.48% |
| Combined coverage | 93.22% | 94.27% | 95.10% |

The follow-up adds 14 workbook package and relationship regression cases,
three reported-result consistency cases, five import metadata cases and two
confirmation cases. It changes no production code. XLSX package branch
destination coverage increases from 88/128 to 103/128 compared with baseline.
The final report has 136 missed statements and 112 missed branch destinations.
No further coverage expansion is required solely to meet a percentage target.

These reports measure executed application paths, not successful assertions.
The final exported diff was checked against the exact post-PR 6 baseline and
contains all 11 intended changed files, including the four new review/test
files. Forward and reverse patch application and Git whitespace checks passed.
The final diff matches the intended patches apart from formatting-only changes.
Inclusion in the merged implementation has been verified against its exact
Git tree. Full local test counts were not supplied; local coverage alone does
not prove successful assertions. The merged-commit CI logs provide independent
execution evidence.

## Merged implementation verification

PR #24 merged at [`c8c1e9c9bb4d5a138baaded3bc36e42936d5344d`](https://github.com/AlessVolpe/FantacalcioDummySystem/commit/c8c1e9c9bb4d5a138baaded3bc36e42936d5344d) on 2026-12-03.
The [quality workflow](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/47009675028) passed 528 database-free
and 159 PostgreSQL tests per platform, including the deterministic adversarial
properties, authorization matrix, independent reconstruction, migration and
controlled concurrency tests. Both strict checkers and OpenAPI validation
passed. The [security workflow](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/47009674910) passed both
dependency audits and secret scanning; scoped commit and release metadata
checks also passed. All four reproduced findings are remediated, with no
additional unresolved critical or high-severity finding demonstrated by this
selected review. The [acceptance record](competition-0.3.0.md) records the exact
jobs, coverage totals, artifact IDs and publication status.

## Residual risk and deferred scope

- Application-level review is not an exhaustive external assessment or ASVS
  compliance certification. Passing regression and property tests verify the
  exercised cases, not the absence of unknown vulnerabilities.
- Byte bounds and cooperative deadlines do not establish hard worker memory,
  network or CPU budgets. Deployment must enforce request limits before ASGI
  buffering, worker timeouts, rate/aggregate quotas and monitoring. Import
  history retention is not bounded by the per-file parser size limit.
- Read-only workbook interpretation does not justify accepting arbitrary
  OOXML. Retain the narrow supported source layout; provider equivalence,
  authorization and authenticity are not inferred from a URL or digest.
- Application row immutability is not protection against privileged DDL,
  trigger disabling, TRUNCATE or direct database insertion. Production role
  separation and backup/restore review remain deployment responsibilities.
- Static native compatibility is not executable validation. CRD integration,
  alternative calendars, experiments, publication and frontend remain out of
  scope. Do not introduce native computations into these tests.
- PR 7 introduced no numerical coverage gate, new dependency or release/version
  change. The release closure records implementation evidence and advances
  application metadata only; exact release-commit verification and source
  prerelease publication remain separate acceptance conditions.

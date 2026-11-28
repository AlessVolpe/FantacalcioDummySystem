# Backend foundations acceptance: 0.2.0

**Status:** complete. All six implementation PRs and closure PR #15 are merged.
The implementation candidate and exact release revision passed verification.
The v0.2.0 source prerelease was published on 2026-11-28.

## Baseline

The following implementation PRs are merged:

| PR | Scope |
| --- | --- |
| [#8](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/8) | Architecture |
| [#9](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/9) | Django initialization |
| [#11](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/11) | PostgreSQL persistence |
| [#12](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/12) | Authentication |
| [#13](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/13) | REST API foundations |
| [#14](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/14) | Backend verification and security hardening |

Verification builds on the [backend](../architecture/backend.md),
[authentication](../architecture/authentication.md),
[REST API](../architecture/rest-api.md) and
[database safety](../adr/0009-secrets-and-database-access.md) contracts.

## Verification procedure

Use Python 3.13, the committed uv lock and the dedicated PostgreSQL 19 testing
profile. Run from the repository root. Do not connect to a production database
or use development data for the integration tests.

```sh
uv sync --locked
uv lock --check
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy
uv run --locked python manage.py check --settings=fantacalciodummysystem.config.settings.static
uv run --locked python -m scripts.check_openapi
uv run --locked pytest --hypothesis-profile=fds-ci --cov --cov-report=
uv run --locked --env-file .env.testing pytest -m integration --ds=fantacalciodummysystem.config.settings.testing --cov --cov-append --cov-report=term-missing --cov-report=xml:coverage.xml --cov-report=html:htmlcov
```

The first pytest command starts a new coverage run; the second appends to it.
Do not run two independent coverage commands and treat the second report as the
combined baseline. CI uploads per-platform XML and HTML reports for 14 days.
The quality workflow also runs in release verification. No numerical coverage
threshold is imposed; record the measured statement and branch coverage rather
than treating execution coverage as a substitute for meaningful assertions.

### Property-based testing

Hypothesis is a development-only dependency. Properties run without a database
under the static settings profile. The default `fds-ci` profile uses up to 100
successful generated examples per property, deterministic generation, no example
database and no per-example wall-clock deadline. Finite domains, explicit
examples, shrinking and rejected candidates can change the actual execution
count. Time budgets are bounded by the CI job timeout. No health checks are
suppressed. Keep strategies small and avoid I/O and database fixtures inside
properties. Generation is reproducible for a fixed test, Python and Hypothesis
version, not a guarantee across dependency upgrades.

To opt into local exploration and retain the failing-example database (ignored
by Git), run:

```sh
uv run --locked pytest tests/properties --hypothesis-profile=fds-explore
```

Persist valuable counterexamples as explicit regression tests. Do not mistake
property-based testing for formal verification. PostgreSQL stateful properties
and mathematical competition invariants belong to later milestones.

### Migration and database safety

The guarded fixture still checks the selected settings, distinct development
and testing identities, database marker, ownership, role privileges, inherited
roles, advisory lock, expected tables and empty application state before
running migrations. Database-free tests cover the rejection branches of these
checks; live PostgreSQL is still required for the real catalog queries and
transactional behavior. Never create or drop a database from the test suite.

A forward-upgrade integration test creates a randomly named temporary schema
inside a transaction on the already guarded test database. A transaction-local
`search_path` isolates it from public tables. It applies the initial account
migration, creates a historical identity with a real password hash, migrates
forward to every leaf, verifies preservation of the identity and verifies that
reapplying the leaf migrations is a no-op. Transaction rollback removes the
isolated schema and restores the search path, including on assertion failure.
No reverse migration of the public schema or developer database is performed.
CI also provisions an empty PostgreSQL database before running the ordinary
integration fixture on both platforms.

## Security review reference

Use the [Django deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/)
and [OWASP ASVS 5.0.0](https://asvs.owasp.org/) as review references. This is a
selected control review, not an ASVS level assessment or certification.

| Review area | Current controls and verification |
| --- | --- |
| ASVS V2 / V4: validation and API | Bounded JSON, duplicate members and non-finite decoded floats rejected, explicit writable fields, bounded pagination, stable HTTP/Problem Details contract; property and runtime-contract tests |
| ASVS V3: browser security | Same-origin sessions, explicit CSRF even for anonymous unsafe operations, cross-origin rejection with a valid token, secure production cookies, no-store responses |
| ASVS V6: authentication | Django hashing and validators, verified identity, single-use expiring tokens, generic mail responses, throttle and failure-path tests |
| ASVS V7: session management | Token rotation, 24-hour idle and seven-day absolute expiration, replay rejection, revocation after password recovery and administrative changes, corrupted metadata rejected |
| ASVS V8: authorization | Default authenticated DRF resources, explicit public exceptions, own-account-only modification, restricted administration; competition permissions deferred |
| ASVS V13: configuration | No committed operational credentials, restricted database profiles, fail-closed production configuration, HTTPS redirect, secure cookies and development-only API documentation |

The database-free production profile tests run `manage.py check --deploy` in a
subprocess with generated synthetic settings. They accept only the specific
HSTS warning `security.W004` (HSTS policy deferred until deployment). Other
warnings or errors fail the test. The normal security audits and secret scan
remain required. No production credential, email or remote database is used.

## Acceptance evidence

### Verified implementation revision

The backend verification PR [#14](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/14)
was squash-merged into `main` at
[`17bb01dd174d3a98a650ec1e4ed4059b94eec9e4`](https://github.com/AlessVolpe/FantacalcioDummySystem/commit/17bb01dd174d3a98a650ec1e4ed4059b94eec9e4).
The following post-merge push workflows completed successfully on 2026-11-28.
All seven required checks passed against that exact implementation revision.

| Required check | Result | Evidence |
| --- | --- | --- |
| Python quality (Linux) | Passed | [Job log](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/46153497543/job/141004994346) |
| Python quality (Windows) | Passed | [Job log](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/46153497543/job/141004994126) |
| Dependency audit (Linux) | Passed | [Job log](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/46153497560/job/141004994025) |
| Dependency audit (Windows) | Passed | [Job log](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/46153497560/job/141004994259) |
| Secret scanning | Passed | [Job log](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/46153497560/job/141004994297) |
| Scoped commit validation | Passed | [Job log](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/46153497505/job/141004993890) |
| Release metadata validation | Passed | [Job log](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/46153497579/job/141004994381) |

Release publication was correctly skipped for this implementation revision:
its application version remained 0.1.1. The subsequent closure revision
triggered the existing release workflow by increasing the package version.

### Implementation acceptance matrix

| Criterion | Evidence/status |
| --- | --- |
| Locked environment, formatting, lint and strict mypy | Passed locally and in both quality jobs |
| Database-free regression and deterministic properties | Passed, 221 tests per CI platform; both Hypothesis profiles passed locally |
| Production configuration and deployment checks | Passed in database-free regression suite; HSTS warning explicitly allowed |
| PostgreSQL database guards, fresh and forward migration, preservation and idempotency | Passed in regression and integration suites on both platforms |
| Identity, session, admin, throttling, recovery and API integration | Passed, 71 integration tests per platform |
| OpenAPI validation, drift and HTTP contract | Passed in both quality jobs |
| Combined coverage | 98% on both platforms and in the maintainer's local report |
| Dependency audits, secret scan, commit and release metadata checks | All passed; see exact job references above |
| Implementation acceptance | Complete |
| Release-revision verification, exact-commit tag and source prerelease | Passed; see release closure evidence below |

### Reproducible baseline

| Metric | Linux | Windows |
| --- | ---: | ---: |
| Database-free tests passed | 221 | 221 |
| PostgreSQL integration tests passed | 71 | 71 |
| Total tests passed | 292 | 292 |
| Strict mypy source files checked | 73 | 73 |
| Application statements | 970 | 970 |
| Executed statements | 955 | 955 |
| Missing statements | 15 | 15 |
| Statement coverage | 98.45% | 98.45% |
| Branch destinations | 198 | 198 |
| Partial branches | 7 | 7 |
| Combined statement and branch coverage (reported) | 98% | 98% |

The maintainer's Windows verification used Python 3.13.11, Django 5.2.19,
Hypothesis 6.170.23 and the PostgreSQL 19 testing profile. Ruff, strict mypy,
both Hypothesis profiles and full regression/integration execution passed
locally. The local combined report progressed from 88% to 98% after adding
focused admin, throttle, lifecycle, HTTP and entry-point tests. The final
local coverage totals match both CI jobs. Coverage.py's combined percentage
is not a standalone branch coverage rate; the reported branch destination
and partial branch counts are preserved separately. No numerical gate or
coverage exclusion is introduced by closure.

The [post-merge Python quality run](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/46153497543)
produced XML and HTML reports in these artifacts:

| Platform | Artifact name | Artifact ID |
| --- | --- | ---: |
| Linux | `backend-coverage-ubuntu-latest-1` | 15267140471 |
| Windows | `backend-coverage-windows-latest-1` | 15266901672 |

Artifacts were available when the acceptance evidence was collected. Their
retention is 14 days under the existing CI policy; workflow logs are also
subject to GitHub retention. Commit and workflow identifiers are durable
references, not a promise of indefinite log/artifact availability. The
numerical results are recorded here independently of those retention periods.

Residual uncovered code includes registration integrity-error recovery,
manager and session defensive paths, password-change throttle exhaustion,
pagination schema generation, generic Problem Details fallback and an API
user-type check. These are recorded as future regression opportunities,
not evidence of defects or grounds for claiming complete security coverage.

### Release closure

The implementation baseline above is distinct from the release commit.
Closure [#15](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/15)
was squash-merged at [`6e0609be3388ae05ca40d1bd91893eb68b6ccd82`](https://github.com/AlessVolpe/FantacalcioDummySystem/commit/6e0609be3388ae05ca40d1bd91893eb68b6ccd82).
The version-only metadata and documentation changes passed all required checks.
The [automatic release run](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/46155074127)
passed all eight jobs, including both quality jobs, both dependency audits,
secret scanning, scoped commits, release metadata and publication.
The lightweight `v0.2.0` tag points to that exact merge commit; the
[GitHub source prerelease](https://github.com/AlessVolpe/FantacalcioDummySystem/releases/tag/v0.2.0)
was published at 14:32:52 UTC on 2026-11-28. It is not a draft or a stable
release. The published tag and its acceptance baseline must not be rewritten.

## Deferred operational and domain requirements

- Production TLS/proxy configuration, HSTS rollout, runtime database-role
  grants, database backups/restores and live deployment checks (0.9.0).
- SMTP provider verification, timing leakage review, distributed abuse
  protection, network limits and scheduled authentication cleanup before
  enabling public email flows.
- Competition roles, resource ownership and immutable revisions (0.3.0).
- Native execution, experiment lifecycle, frontend, research and publishing
  interfaces in their respective milestones.
- Full external security assessment, penetration testing and ASVS compliance
  assessment are not represented by this acceptance record.

A verified foundation release is not an operational public-service release.

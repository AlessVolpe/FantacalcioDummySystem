# Backend foundations acceptance: 0.2.0

**Status:** implementation verification in progress (PR 6). This is the
acceptance procedure, not a declaration that the candidate has passed. Record
actual local and CI evidence in the release closure PR. The package remains
0.1.1 until that PR.

## Baseline

The following implementation PRs are merged:

| PR | Scope |
| --- | --- |
| [#8](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/8) | Architecture |
| [#9](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/9) | Django initialization |
| [#11](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/11) | PostgreSQL persistence |
| [#12](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/12) | Authentication |
| [#13](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/13) | REST API foundations |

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

## Acceptance evidence (complete during release closure)

| Item | Evidence/status for the PR 6 candidate |
| --- | --- |
| Locked environment, Ruff, strict mypy | Pending |
| Database-free regression and deterministic property tests | Pending |
| Production settings and deployment checks | Pending |
| PostgreSQL migration and upgrade verification | Pending |
| PostgreSQL identity, security, session and API integration tests | Pending |
| Committed OpenAPI validation and runtime contract | Pending |
| Combined coverage baseline (Linux and Windows) | Pending |
| Secret scan, dependency audits, commit and release metadata policy | Pending |
| Local acceptance and CI workflow links | Pending |

Record actual test totals, both coverage reports and immutable commit/workflow
references at closure. An acceptance record must not be marked complete merely
because the implementation exists.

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

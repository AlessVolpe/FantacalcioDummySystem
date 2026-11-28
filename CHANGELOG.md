# Changelog

This file records notable application changes by release. Application versions
are independent of Central Ranking Dogma's version sequence.

## [Unreleased]

The current implementation milestone is 0.3.0 (Competition management).
See the [roadmap](docs/roadmap.md) for its planned PR sequence and exit criteria.

- Record verified v0.2.0 publication and establish competition ownership,
  source data, immutable revisions and authorized import ADRs.
- Document the canonical FDS JSON and Fantagazzetta calendar XLSX import
  scope, without introducing runtime code or dependencies.

## [0.2.0] - Backend foundations

The second foundation milestone establishes a verified Django backend and
versioned HTTP contract for the future research application. The six
implementation PRs are merged; source prerelease publication is performed by
[automatic release verification](docs/releasing.md) after the closure merge.
This is not a deployed service or a stable application release.

### Added

- Backend stack, identity and REST conventions in ADRs 0006–0008; secret
  isolation and PostgreSQL role separation in ADR 0009 ([#8][pr8], [#9][pr9],
  [#11][pr11]).
- Django 5.2 LTS, separate static/development/testing/production settings,
  management commands, ASGI and WSGI entry points, a UUID-based custom user
  model and initial migration ([#9][pr9]).
- PostgreSQL 19 persistence, native and local Compose provisioning, dedicated
  test identities and a guarded real-database integration suite; disposable
  PostgreSQL provisioning on Linux and Windows CI ([#11][pr11]).
- Email-first registration and verification, login/logout, password recovery
  and change, own-identity retrieval, restricted Django administration and
  expired authentication-state cleanup ([#12][pr12]).
- `/api/v1/` REST foundations using Django REST Framework, own display-name
  editing, bounded page-number pagination, anonymous liveness and database
  readiness probes, committed OpenAPI 3.1 and drift checks, and development
  Swagger UI/ReDoc with self-hosted assets ([#13][pr13]).
- Hypothesis as a development-only dependency, bounded deterministic
  database-free properties and an optional exploratory profile; production,
  migration, session, admin, API and failure-path regression suites
  ([#14][pr14]).

### Changed

- Preserve Django session authentication while introducing DRF for new REST
  resources. Replace the initial nested authentication error envelope with RFC
  9457 Problem Details, retaining stable authentication codes and status
  semantics. Swagger UI acquires fresh CSRF tokens for unsafe requests
  ([#13][pr13]).
- Reject duplicate JSON members, malformed UTF-8, nonstandard constants and
  non-finite decoded floating-point values; bound request parsing and reject
  unauthorized writable fields ([#13][pr13], [#14][pr14]).
- Collect combined statement and branch coverage from database-free and real
  PostgreSQL suites, with per-platform XML/HTML CI artifacts and no mandatory
  numerical coverage threshold ([#14][pr14]).
- Advance application metadata and its locked editable package to 0.2.0;
  API v1 and native wire versions remain independent. No dependency upgrades
  or runtime changes are introduced by release closure.

### Security

- Require canonical ASCII email identities, verified active accounts, Django
  password hashing and validators, single-use expiring token digests and
  generic email responses ([#9][pr9], [#12][pr12]).
- Enforce CSRF on unsafe browser requests, database-backed sessions with
  24-hour inactivity and seven-day absolute limits, session rotation and
  revocation, and shared per-identity/per-IP throttling; do not trust forwarded
  client address headers ([#12][pr12], [#14][pr14]).
- Restrict writable identity fields and administrative operations, disable
  production email flows and API documentation by default, require explicit
  production secrets/hosts and secure cookies, and preserve dedicated test
  database safety checks ([#11][pr11]–[#14][pr14]).
- Review selected OWASP ASVS 5.0.0 control areas and Django deployment checks;
  defer HSTS and other deployment-specific acceptance requirements
  ([#14][pr14]).

### Verification

- All six implementation PRs merged. The post-merge backend candidate
  `17bb01d` passed all seven required checks on 2026-11-28.
- Linux and Windows each passed 221 database-free tests and 71 PostgreSQL
  integration tests, strict mypy for 73 source files and OpenAPI validation.
  Both dependency audits, secret scanning and commit/release metadata checks
  also passed.
- Combined coverage is 98% on both platforms: 955 of 970 statements executed
  (98.45% statement coverage), 15 missing statements, 198 branch destinations
  and seven partial branches.
- Fresh and forward migrations, historical identity preservation and migration
  idempotency verified against PostgreSQL; no downgrade or reset of the public
  test schema is needed for upgrade testing.
- See the [backend acceptance record](docs/verification/backend-0.2.0.md) for
  the exact verified commit, CI logs, coverage artifact references and deferred
  requirements. Closure PR #15 passed release-revision verification and the
  [v0.2.0 source prerelease](https://github.com/AlessVolpe/FantacalcioDummySystem/releases/tag/v0.2.0) was published on 2026-11-28.

### Limitations

Competition models and resource permissions, native engine integration,
background experiments, frontend and research/publication interfaces remain
unimplemented. Production SMTP delivery, timing defenses, distributed abuse
protection, TLS/proxy/HSTS configuration, runtime database privileges, backups
and external security assessment remain deferred. Coverage is not proof of
correctness or ASVS compliance. The legacy CLI still prints its scaffold
message. The next milestone is 0.3.0 (Competition management).

## [0.1.1] - Repository foundations

The first foundation release establishes the development and governance
infrastructure of Fantacalcio Dummy System. It is an installable Python
scaffold, not a usable web application.

### Added

- AGPL-3.0-only licensing, contribution and security policies, code of conduct,
  issue and pull request templates, and default code ownership ([#1][pr1]).
- Locked development tooling with uv, Ruff, strict mypy, pytest, coverage,
  EditorConfig and local Git hooks ([#2][pr2]).
- Linux and Windows CI, scoped Conventional Commit validation and regression
  tests, dependency auditing and Dependabot configuration ([#3][pr3]).
- Canonical architectural documentation, five ADRs, module boundaries, research
  data flow and milestone exit criteria ([#6][pr6]).

### Changed

- Enforced consistent text line endings across platforms ([#3][pr3]).
- Updated `actions/setup-python` from 7.0.0 to 7.1.0 ([#4][pr4]).
- Updated `astral-sh/setup-uv` from 10.3.3 to 10.4.0 ([#5][pr5]).
- Advanced application package metadata to 0.1.1 without changing runtime
  dependencies or application behavior.

### Limitations

Django, persistence, authentication, the frontend, native engine integration
and research workflows remain unimplemented. The entry point still prints the
scaffold greeting. This version does not provide a deployable research service.

## [0.1.0] - Initial scaffold

- Established the Python 3.13 package scaffold and uv project configuration.
- Introduced the project overview and historical context.
- This is a historical package version, not a claimed published GitHub release.

[pr1]: https://github.com/AlessVolpe/FantacalcioDummySystem/pull/1
[pr2]: https://github.com/AlessVolpe/FantacalcioDummySystem/pull/2
[pr3]: https://github.com/AlessVolpe/FantacalcioDummySystem/pull/3
[pr4]: https://github.com/AlessVolpe/FantacalcioDummySystem/pull/4
[pr5]: https://github.com/AlessVolpe/FantacalcioDummySystem/pull/5
[pr6]: https://github.com/AlessVolpe/FantacalcioDummySystem/pull/6
[pr8]: https://github.com/AlessVolpe/FantacalcioDummySystem/pull/8
[pr9]: https://github.com/AlessVolpe/FantacalcioDummySystem/pull/9
[pr11]: https://github.com/AlessVolpe/FantacalcioDummySystem/pull/11
[pr12]: https://github.com/AlessVolpe/FantacalcioDummySystem/pull/12
[pr13]: https://github.com/AlessVolpe/FantacalcioDummySystem/pull/13
[pr14]: https://github.com/AlessVolpe/FantacalcioDummySystem/pull/14

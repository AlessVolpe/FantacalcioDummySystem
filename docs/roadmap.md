# Development roadmap

This ledger records the proposed application milestones, independently of CRD's
version sequence. Version targets are planning labels, not release promises.

## 0.1.x: Repository foundations

**Status:** completed in the 0.1.1 foundation baseline.

| GitHub PR | Deliverable | Status |
| --- | --- | --- |
| [#1](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/1) | Governance, AGPL licensing and contribution policy | Merged |
| [#2](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/2) | uv development group, Ruff, mypy, pytest and local hooks | Merged |
| [#3](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/3) | CI, scoped commit policy and security audit | Merged |
| [#6](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/6) | Architectural documentation, ADRs and roadmap | Merged |

Routine GitHub Actions dependency maintenance also landed in
[#4](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/4)
(`actions/setup-python` 7.0.0 to 7.1.0) and
[#5](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/5)
(`astral-sh/setup-uv` 10.3.3 to 10.4.0).

### Foundation acceptance

- Documentation and architectural decisions merged in #6.
- Repository ruleset recorded as enabled in the [maintained README](../README.md#development-status); administrative configuration remains the maintainer's responsibility.
- Successful main-branch workflow runs on the pre-closure commit
  [`e4c9944`](https://github.com/AlessVolpe/FantacalcioDummySystem/commit/e4c994448ed4c38fa92ec869a4d2cd388f615efa):
  [Python quality](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/45402187780),
  [commit policy](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/45402187785),
  [dependency security](https://github.com/AlessVolpe/FantacalcioDummySystem/actions/runs/45402187873).
- Follow the current [automatic release procedure](releasing.md) for releases;
  do not manually create release tags.

The current implementation milestone is **0.3.0: Competition management**.
See the [changelog](../CHANGELOG.md) for the foundation release records.

## Implementation milestones

| Target | Milestone | Exit criteria |
| --- | --- | --- |
| 0.2.0 | Backend foundations | Django configuration, selected DB, migrations, authentication/access foundation and API/error conventions verified locally and in CI |
| 0.3.0 | Competition management | Authorized creation/editing of competitions, stable team UUIDs, original calendar, scores and rules; immutable revision and import validation tests |
| 0.4.0 | Native integration | Pinned CRD artifact; JSON CLI v1 adapter; real executable tests for validation, resolution, simulation, errors, timeouts and replay |
| 0.5.0 | Experiment lifecycle | Persistent jobs, duplicate-safe dispatch/recovery, cancellation, bounded resources, validated results and provenance |
| 0.6.0 | Frontend foundations | React/TypeScript build, routes, access flows, API integration and frontend CI |
| 0.7.0 | Research interface | Basic and advanced results, baseline comparisons, explicit partial status and bounded example inspection |
| 0.8.0 | Publication and sharing | Authorized public projections, consistent anonymization and exports with provenance; privacy regression tests |
| 0.9.0 | Deployment and validation | Reproducible Docker Compose deployment, Linux integration, backups/restores, operational limits and end-to-end tests |
| 1.0.0 | First stable release | Documented independently deployable research application; supported versions and limitations, reproducibility and security review |

## 0.2.0: Backend foundations

**Status:** complete. All six implementation PRs and closure PR #15 are merged.
The [backend acceptance record](verification/backend-0.2.0.md) records both the
verified implementation candidate and the published [v0.2.0 source prerelease](https://github.com/AlessVolpe/FantacalcioDummySystem/releases/tag/v0.2.0).

| PR (milestone sequence) | Deliverable | Acceptance criteria | Status |
| --- | --- | --- | --- |
| 1 | Architecture | ADRs 0006–0008 reviewed and merged | [#8](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/8) merged |
| 2 | Django initialization | Django 5.2 LTS, settings, management commands, custom email/UUID user model and initial migration; database-free checks; real PostgreSQL migration verification in PR 3 | [#9](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/9) merged |
| 3 | Persistence | PostgreSQL Compose, host uv workflow, migration and real database tests; CI and reusable release workflows provision PostgreSQL on supported runners | [#11](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/11) merged |
| 4 | Authentication | Public registration, verification, recovery, login/logout, session and CSRF checks, access controls and abuse protection | [#12](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/12) merged |
| 5 | API foundations | Versioned REST resources, OpenAPI, consistent errors, bounded pagination, health checks and explicit permissions | [#13](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/13) merged |
| 6 | Backend verification | Fresh/forward migrations, migration drift checks, strict typing, security settings, deterministic property tests, integration tests and combined branch coverage on Linux and Windows, updated documentation | [#14](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/14) merged |
| Closure | Release | Changelog, actual acceptance evidence, version bump and automatic v0.2.0 release | [#15](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/15) merged; published |

The verified candidate passed 292 tests with 98% combined coverage on each
platform. The release closure advances the application package from 0.1.1 to
0.2.0 without introducing additional functionality.
Track the Django 6.2 LTS upgrade as a priority when stable and compatible,
independent of the milestone sequence ([ADR 0006](adr/0006-backend-stack.md)).

## 0.3.0: Competition management

**Status:** architecture established in the milestone kickoff PR; implementation
pending. See [competition architecture](architecture/competitions.md),
[import contract](architecture/competition-import.md) and
[acceptance procedure](verification/competition-0.3.0.md).

| PR | Deliverable | Acceptance boundary |
| --- | --- | --- |
| 0 | Architecture and housekeeping | Record v0.2.0 publication; ADRs 0010–0012 and planned acceptance criteria |
| 1 | Competition persistence and ownership | Seasonal private competition, lifecycle, owner-scoped service, migrations, extended guarded PostgreSQL fixture |
| 2 | Teams and original calendar | Stable UUIDs, directed fixtures, explicit league-round and Serie A mappings, participation and cross-competition constraints |
| 3 | Scores and rules | Exact integer tenths, pending/final semantics, complete rule configuration and validation |
| 4 | Immutable revisions | Atomic canonical snapshots, declared sporting policy, provenance, digest, concurrency and immutability guarantees |
| 5 | REST resources | Owner-scoped reads/writes, lifecycle actions, revisions, pagination, Problem Details, CSRF and generated OpenAPI |
| 6 | Historical imports | Canonical FDS JSON and the supplied Fantagazzetta calendar XLSX layout, bounded preview/apply, explicit mapping and rollback |
| 7 | Milestone verification | Fresh/forward migration, concurrency, property and authorization tests, security review and combined coverage |
| 8 | Release closure | Actual acceptance evidence, documentation, version bump and automatic v0.3.0 publication |

Keep the package at 0.2.0 through implementation. CRD v3.1.4/wire 1.0 is the
reference for snapshot semantics, not an executable dependency until 0.4.0.
No native execution, ranking calculations, alternative calendar generation,
background jobs or frontend implementation belongs to this milestone.

Before beginning 0.4.0, review the target CRD release and its sporting-rule
contract. Configurable championship points and ranking criteria (including
head-to-head mini-tables) are priorities for provider-compatible experiments.
The v1 snapshot can preserve policies that CRD v3.1.4 cannot execute. Do not
silently downgrade them; native compatibility must be established by the
adapter. The CRD milestone and wire evolution are planned separately.

## Before implementation

Resolve import scoring-basis confirmation and exact implementation details in
0.3.0; supported native artifact and schema compatibility in 0.4.0; broker,
retries, quotas and retention in
0.5.0. Publication and anonymization requirements must be considered in the
data model early, even if public endpoints are deferred. Do not install all
future dependencies in the foundation PR.

Maintain the [ADR register](adr/README.md) and [system architecture](architecture/system.md)
as each milestone progresses. Record actual verification evidence separately from
planned exit criteria.

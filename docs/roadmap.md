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

The competition management (0.3.0) implementation is verified. The next
implementation milestone is **0.4.0: Native integration**, following successful
0.3.0 release closure.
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
| 1.0.0 | First stable release | Documented independently deployable research application; supported versions and limitations, reproducibility and security review; verified post-quantum readiness and cryptographic agility |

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

**Status:** implementation complete and verified on Linux and Windows.
Release closure advances package metadata to 0.3.0; the automatic source
prerelease requires exact-release-commit verification. See the
[competition architecture](architecture/competitions.md),
[implemented import contract](architecture/competition-import-v1.md),
[acceptance record](verification/competition-0.3.0.md) and
[security review](verification/competition-security-review-0.3.0.md).

| PR (milestone sequence) | Deliverable | Acceptance boundary | Status |
| --- | --- | --- | --- |
| 0 | Architecture and housekeeping | v0.2.0 publication record; ADRs 0010–0012 | [#16](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/16) merged |
| 1 | Competition persistence and ownership | Seasonal private competition, lifecycle, owner-scoped service and migrations | [#17](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/17) merged |
| 2 | Teams and original calendar | Stable UUIDs, directed fixtures, round/day mapping and participation constraints | [#18](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/18) merged |
| 3 | Scores and rules | Exact tenths, pending/final, complete rule configuration and validation | [#20](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/20) merged |
| 4 | Immutable revisions | Atomic canonical snapshots, policy, provenance, digest and immutability | [#21](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/21) merged |
| 5 | REST resources | Owner-scoped operations, version headers, pagination, CSRF, Problem Details and OpenAPI | [#22](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/22) merged |
| 6 | Historical imports | Canonical FDS JSON and supported Fantagazzetta XLSX, bounded preview/apply, mapping and rollback | [#23](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/23) merged |
| 7 | Milestone verification | Migration, concurrency, property, authorization and security review | [#24](https://github.com/AlessVolpe/FantacalcioDummySystem/pull/24) merged |
| 8 | Release closure | Actual acceptance evidence, documentation, version bump and automatic v0.3.0 publication | Publication pending exact-commit workflow |

The verified candidate passed 687 tests with 95% combined coverage (rounded)
on both platforms. Application metadata advances from 0.2.0 to 0.3.0 without
additional functionality. CRD v3.1.4/wire 1.0 remains the reference for snapshot
semantics, not an executable dependency until 0.4.0. Native execution, ranking
calculations, alternative calendar generation, background jobs and frontend
implementation remain outside this milestone.

Before beginning 0.4.0, review the target CRD release and its sporting-rule
contract. Configurable championship points and ranking criteria (including
head-to-head mini-tables) are priorities for provider-compatible experiments.
The v1 snapshot can preserve policies that CRD v3.1.4 cannot execute. Do not
silently downgrade them; native compatibility must be established by the
adapter. The CRD milestone and wire evolution are planned separately.

## Cross-cutting cryptographic agility and post-quantum readiness

[ADR 0013](adr/0013-cryptographic-agility.md) establishes the accepted direction.
Maintain the [cryptographic inventory](security/cryptographic-inventory.md),
[threat model](security/post-quantum-threat-model.md) and
[research case study](research/post-quantum-case-study.md). This adds no separate
version milestone and does not reopen the 0.3.0 implementation baseline.

| Milestone | Work and acceptance evidence |
| --- | --- |
| 0.4.0 | Complete source/dependency inventory, refine threat model, identify native artifact trust and acquisition boundaries; no cryptographic dependency added without a demonstrated need |
| 0.5.0 | Define versioned manifest/provenance boundary, worker data minimization and broker/worker trust policy |
| 0.6.0 | Isolated hybrid TLS prototype; client interoperability, actual negotiation and fallback tests |
| 0.7.0 | Expose reproducibility and verification metadata where appropriate; do not imply unimplemented signing |
| 0.8.0 | Implement and independently verify PQ research signatures, trust/key lifecycle and authorized privacy-preserving exports |
| 0.9.0 | Deploy and test required hybrid TLS, encrypted backups and recovery, rotation, resource budgets, network trust boundaries and benchmarks |
| 1.0.0 | Verify deployed controls, reproducible evidence, migration/rotation and residual classical dependencies; unresolved critical requirements block stable acceptance |

Review algorithm standards and supported providers at the owning milestone.
Hybrid key establishment does not imply PQ certificate authentication, and
cryptography does not replace existing authorization or privacy requirements.

## Before implementation

Import scoring-basis confirmation and the supported transport are resolved in
0.3.0. Resolve the supported native artifact and schema compatibility in 0.4.0;
resolve broker, retries, quotas and retention in 0.5.0. Publication and anonymization requirements must be considered in the
data model early, even if public endpoints are deferred. Do not install all
future dependencies in the foundation PR.

Maintain the [ADR register](adr/README.md) and [system architecture](architecture/system.md)
as each milestone progresses. Record actual verification evidence separately from
planned exit criteria.

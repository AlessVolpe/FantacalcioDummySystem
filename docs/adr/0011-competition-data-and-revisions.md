# ADR 0011: Competition source data and immutable revisions

**Status:** Accepted 2026-11-28; source data and revisions implemented in PRs
1–4, import provenance in PR 6; verified in PR 7. See the
[competition acceptance record](../verification/competition-0.3.0.md).

## Context

Counterfactual experiments must hold observed team performances fixed while
varying fixtures. Editing the historical dataset must not change an earlier
experiment's inputs. A complete source snapshot is small and naturally maps to
CRD's JSON subprocess boundary, but mutable source data benefits from relational
constraints and queryability.

## Decision

Use normalized PostgreSQL records for the editable competition, teams, rounds,
directed fixtures, independent team/matchday scores and rules. Store explicit
league-round and Serie A matchday mapping; do not attach scores to opponents.
Use integer tenths, exact decimal conversion and explicit FINAL/PENDING status.
Keep rule configurations complete and versioned, and resolve a selected default
preset explicitly before freezing a revision. Never infer rules from reported
match outcomes or confuse a pending zero with a finalized zero.

Use an immutable, self-contained JSONB snapshot for each explicitly created
revision, plus relational competition reference, revision number, format
version, source version, creator, timestamp, provenance and content digest.
A snapshot copies data, including historical names, not references to mutable
rows. Canonical serialization and digest rules must be specified and tested;
JSONB storage ordering is not the canonical byte representation. No automatic
revision is created on every edit. Future experiments may freeze or reuse a
validated revision. No user-facing update or delete operation exists for a
revision. Enforce immutability beyond UI/serializer conventions, including
ordinary database update/delete paths; migrations and future lawful erasure
require separately controlled procedures.

All writes to the aggregate, including imports and snapshot creation, must
serialize against the same competition lock and use a monotonic source version
for stale-write detection. Allocate revision numbers within the locked
transaction and enforce uniqueness at the database boundary. Readers must
never observe a partially applied import or partially created revision.

Use [CRD v3.1.4 JSON CLI v1](https://github.com/AlessVolpe/CentralRankingDogma/blob/v3.1.4/docs/integration/json-cli-v1.md)
and its [request schema](https://github.com/AlessVolpe/CentralRankingDogma/blob/v3.1.4/schemas/leaderboard-cli-v1-request.schema.json)
as the design reference. The FDS snapshot version is distinct from native wire
version 1.0. The native request envelope is assembled in 0.4.0; no executable
or duplicated ranking/resolution/generation algorithm is introduced in 0.3.0.

## Consequences

The hybrid representation requires deterministic projection and cross-record
validation. It avoids mutable references and extensive normalized revision
joins. Keep original historical data and optional provider observations distinct
from calculated results. See [competition architecture](../architecture/competitions.md)
for invariants and [ADR 0012](0012-authorized-competition-import.md) for imports.
